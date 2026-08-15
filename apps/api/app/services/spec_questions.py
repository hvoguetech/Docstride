"""Spec clarifying/open questions — capture, and fold answers back into refinement.

The drafting/planning agents raise questions (spec_writer's "Open questions" markdown section;
spec_planner's structured ``clarifying_questions``). This service persists them as
:class:`SpecQuestion` rows (deduped per document), and exposes the answered Q&A so a refine /
re-plan run can honor them — closing the ask → answer → refine loop. Answering itself is a
human action done at the API layer.
"""

from __future__ import annotations

import re
from typing import Optional

from sqlalchemy.orm import Session

from ..models.document import Document, SpecQuestion, next_question_ref

# The "Open questions" section a drafting agent appends — matched leniently because models vary
# the format. The HEADING may be a real markdown heading ("## Open Questions") OR a bare/bold line
# ("Open questions", "**Open Questions:**") — the title-only anchor ($ after the words) avoids
# matching prose that merely mentions "open questions". The ITEMS likewise vary: "-"/"*"/"1."
# bullets, or bare "Topic: question?" lines with no bullet at all.
_OPEN_Q_HEADING = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*|__)?[ \t]*"
    r"(?:open\s+questions|clarifying\s+questions|open\s+issues)"
    r"[ \t]*:?[ \t]*(?:\*\*|__)?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_HEADING = re.compile(r"^#{1,6}\s+", re.MULTILINE)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)\s*$")
# MCQ: the drafting agent appends candidate answers as a trailing "[a | b | c]" (atlas #310), and
# marks multi-select questions with "select all"/"all that apply" phrasing.
_OPTIONS = re.compile(r"\[([^\[\]]+)\]\s*$")
_MULTI = re.compile(r"select all|all that apply|choose all|multi[- ]?select", re.IGNORECASE)


def _parse_question(text: str) -> dict:
    """Split one raw question line into {question, options, multi}. A trailing "[a | b | c]" is
    lifted out as MCQ options; the remaining text is the question."""
    text = text.strip().strip("*_").strip()
    options: list[str] = []
    m = _OPTIONS.search(text)
    if m:
        options = [o.strip().strip("*_").strip() for o in m.group(1).split("|")]
        options = [o for o in options if o]
        text = text[: m.start()].strip()
    return {"question": text, "options": options, "multi": bool(_MULTI.search(text))}


def _open_q_section(markdown: str):
    """(heading_start, body_start, body_end) span of the Open-questions section — its body runs
    from after the heading line to the next markdown heading or EOF — or None when absent."""
    m = _OPEN_Q_HEADING.search(markdown)
    if not m:
        return None
    nxt = _HEADING.search(markdown, m.end())
    return (m.start(), m.end(), nxt.start() if nxt else len(markdown))


def parse_open_questions(markdown: Optional[str]) -> list[dict]:
    """Extract the questions under an 'Open questions' heading of a spec draft as
    ``[{question, options, multi}]`` (or []). Handles bulleted items AND bare 'Topic: question?'
    lines, and lifts a trailing "[a | b | c]" into MCQ options — models don't always use bullets."""
    if not markdown:
        return []
    span = _open_q_section(markdown)
    if span is None:
        return []
    _, body_start, body_end = span
    out: list[dict] = []
    for line in markdown[body_start:body_end].splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        bm = _BULLET.match(line)
        if bm:
            q = bm.group(1)
        elif "?" in raw or _OPTIONS.search(raw):
            q = raw          # a non-bulleted question line, e.g. "Platform: Is this ...? [a | b]"
        else:
            continue
        item = _parse_question(q)
        if item["question"]:
            out.append(item)
    return out


def strip_open_questions(markdown: Optional[str]) -> str:
    """Remove the 'Open questions' section (heading + body) from a draft, so the questions live
    only in the answerable panel — not duplicated as prose in the spec body. Returns the draft
    unchanged when there is no such section."""
    if not markdown:
        return markdown or ""
    span = _open_q_section(markdown)
    if span is None:
        return markdown
    head_start, _, body_end = span
    return (markdown[:head_start].rstrip() + "\n" + markdown[body_end:].lstrip()).rstrip() + "\n"


def _norm(q: str) -> str:
    return " ".join((q or "").lower().split())


def capture(db: Session, document: Document, questions: list, source: str) -> int:
    """Upsert ``questions`` for ``document`` (dedup by normalized text vs. all existing rows).
    Each item is a plain question string OR a ``{question, options, multi}`` dict (MCQ, atlas
    #310). Returns how many NEW rows were added. Never raises on empty input."""
    fresh: list[tuple[str, list, bool]] = []
    for it in (questions or []):
        if isinstance(it, dict):
            q = (it.get("question") or "").strip()
            opts = [str(o).strip() for o in (it.get("options") or []) if str(o).strip()]
            multi = bool(it.get("multi"))
        else:
            q, opts, multi = str(it).strip(), [], False
        if q:
            fresh.append((q, opts, multi))
    if not fresh:
        return 0
    seen = {
        _norm(row[0])
        for row in db.query(SpecQuestion.question).filter(SpecQuestion.document_id == document.id).all()
    }
    # Seed the Q-n counter once, then increment per new row (atlas #612) — avoids a query per insert.
    base = next_question_ref(db, document.id)
    bm = re.match(r"Q-(\d+)$", base)
    n = int(bm.group(1)) if bm else 1
    added = 0
    for q, opts, multi in fresh:
        if _norm(q) in seen:
            continue
        db.add(SpecQuestion(document_id=document.id, ref=f"Q-{n}", question=q, options=opts, multi=multi,
                            source=source, status="open"))
        n += 1
        seen.add(_norm(q))
        added += 1
    if added:
        db.flush()
    return added


def answered_pairs(db: Session, document_id) -> list[dict]:
    """``[{question, answer}]`` for answered questions — the refine / re-plan context."""
    rows = (
        db.query(SpecQuestion)
        .filter(SpecQuestion.document_id == document_id, SpecQuestion.status == "answered")
        .order_by(SpecQuestion.created_at)
        .all()
    )
    return [{"question": r.question, "answer": r.answer or ""} for r in rows]


# ── §15 taxonomy classification (atlas #612) ──────────────────────────────────────────────────

from ..models.document import SPEC_QUESTION_CLASSIFICATIONS  # noqa: E402

_CLASSIFY_SYSTEM = (
    "You triage a product spec's OPEN questions by epistemic type. For each, pick exactly one: "
    "'needs_decision' (a product/scope fork a human must choose), 'unknown' (we genuinely lack the "
    "answer and must go find it), or 'inferred' (a reasonable default answer can be assumed pending "
    "confirmation). Never 'known' — those are already answered. Reply with STRICT JSON only."
)


def classify(db: Session, doc, workspace_slug: Optional[str] = None) -> int:
    """LLM-triage the spec's OPEN questions into the §15 taxonomy (atlas #612). Only touches
    ``status == 'open'`` rows; sets ``classification``. Returns how many were reclassified. Best-effort
    — a model/parse failure leaves classifications unchanged. Answering is still a human action."""
    import json

    from . import llm
    from .impact_analysis import _extract_json

    rows = (db.query(SpecQuestion)
            .filter(SpecQuestion.document_id == doc.id, SpecQuestion.status == "open")
            .order_by(SpecQuestion.created_at.asc()).all())
    if not rows:
        return 0
    by_id = {str(r.id): r for r in rows}
    q_lines = "\n".join(f"- id={i}: {r.question}" for i, r in by_id.items())
    user = (
        f"# Spec: {doc.title}\n\n# Open questions\n{q_lines}\n\n"
        'Return JSON: {"questions":[{"id":"<id above>","classification":'
        '"needs_decision"|"unknown"|"inferred"}]}. Classify every id.'
    )
    raw = llm.call_llm(_CLASSIFY_SYSTEM, user, stage="spec_writer", workspace_slug=workspace_slug)
    if not raw:
        return 0
    try:
        parsed = json.loads(_extract_json(raw))
        items = parsed.get("questions") if isinstance(parsed, dict) else None
    except Exception:
        return 0
    changed = 0
    for it in (items or []):
        if not isinstance(it, dict):
            continue
        row = by_id.get(str(it.get("id") or ""))
        cls = it.get("classification")
        if row is None or cls not in SPEC_QUESTION_CLASSIFICATIONS or cls == "known":
            continue
        if row.classification != cls:
            row.classification = cls
            changed += 1
    if changed:
        db.commit()
    return changed
