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

from ..models.document import Document, SpecQuestion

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


def _open_q_section(markdown: str):
    """(heading_start, body_start, body_end) span of the Open-questions section — its body runs
    from after the heading line to the next markdown heading or EOF — or None when absent."""
    m = _OPEN_Q_HEADING.search(markdown)
    if not m:
        return None
    nxt = _HEADING.search(markdown, m.end())
    return (m.start(), m.end(), nxt.start() if nxt else len(markdown))


def parse_open_questions(markdown: Optional[str]) -> list[str]:
    """Extract the questions under an 'Open questions' heading of a spec draft (or []). Handles
    both bulleted items AND bare 'Topic: question?' lines — models don't always use bullets."""
    if not markdown:
        return []
    span = _open_q_section(markdown)
    if span is None:
        return []
    _, body_start, body_end = span
    out: list[str] = []
    for line in markdown[body_start:body_end].splitlines():
        raw = line.strip()
        if not raw or raw.startswith("#"):
            continue
        bm = _BULLET.match(line)
        if bm:
            q = bm.group(1)
        elif "?" in raw:
            q = raw          # a non-bulleted question line, e.g. "Platform: Is this ...?"
        else:
            continue
        q = q.strip().strip("*_").strip()
        if q:
            out.append(q)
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


def capture(db: Session, document: Document, questions: list[str], source: str) -> int:
    """Upsert ``questions`` for ``document`` (dedup by normalized text vs. all existing rows).
    Returns how many NEW rows were added. Never raises on empty input."""
    fresh = [q.strip() for q in (questions or []) if q and q.strip()]
    if not fresh:
        return 0
    seen = {
        _norm(row[0])
        for row in db.query(SpecQuestion.question).filter(SpecQuestion.document_id == document.id).all()
    }
    added = 0
    for q in fresh:
        if _norm(q) in seen:
            continue
        db.add(SpecQuestion(document_id=document.id, question=q, source=source, status="open"))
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
