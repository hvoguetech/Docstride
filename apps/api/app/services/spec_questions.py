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

# Bullets under an "Open questions" heading in a spec_writer draft.
_OPEN_Q_HEADING = re.compile(r"^#{1,6}\s*open\s+questions\b.*$", re.IGNORECASE | re.MULTILINE)
_HEADING = re.compile(r"^#{1,6}\s+", re.MULTILINE)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)\s*$")


def parse_open_questions(markdown: Optional[str]) -> list[str]:
    """Extract the bullet items under an 'Open questions' heading of a spec draft (or [])."""
    if not markdown:
        return []
    m = _OPEN_Q_HEADING.search(markdown)
    if not m:
        return []
    rest = markdown[m.end():]
    nxt = _HEADING.search(rest)  # the section ends at the next heading
    section = rest[: nxt.start()] if nxt else rest
    out: list[str] = []
    for line in section.splitlines():
        bm = _BULLET.match(line)
        if bm:
            # Strip a trailing bold/italic marker noise and surrounding whitespace.
            q = bm.group(1).strip().strip("*_").strip()
            if q:
                out.append(q)
    return out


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
