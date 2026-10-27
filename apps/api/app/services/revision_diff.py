"""Reading and comparing document revisions — for agents working against a pinned spec version
(agent-safety hardening D): the text of a revision, a section-level change summary, and a bounded
unified diff."""

from __future__ import annotations

import difflib
from typing import Optional

from sqlalchemy.orm import Session

from ..models.document import Document, DocumentRevision
from . import section_merge

DIFF_MAX_CHARS = 20000


def revision_text(rev: Optional[DocumentRevision]) -> str:
    return ((rev.content_text if rev is not None else "") or "")


def published_revision(db: Session, doc: Document, number: int) -> Optional[DocumentRevision]:
    """Revision ``number`` of ``doc`` — never the working draft."""
    rev = (db.query(DocumentRevision)
           .filter(DocumentRevision.document_id == doc.id, DocumentRevision.revision_number == number)
           .first())
    if rev is None or (doc.draft_revision_id is not None and rev.id == doc.draft_revision_id):
        return None
    return rev


def live_revision(db: Session, doc: Document) -> Optional[DocumentRevision]:
    if not doc.current_revision_id:
        return None
    return db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()


def section_summary(old_text: str, new_text: str) -> dict:
    """``{added, removed, modified, headings: [...]}`` between two bodies (by markdown section)."""
    out = {"added": 0, "removed": 0, "modified": 0, "headings": []}
    for s in section_merge.diff_sections(old_text or "", new_text or ""):
        if s["status"] in ("added", "removed", "modified"):
            out[s["status"]] += 1
            out["headings"].append({"heading": s["heading"] or "(top)", "change": s["status"]})
    out["headings"] = out["headings"][:30]
    return out


def unified_diff(old_text: str, new_text: str, *, from_label: str, to_label: str,
                 max_chars: int = DIFF_MAX_CHARS) -> tuple[str, bool]:
    """A unified diff of two bodies, cut at ``max_chars``. Returns (diff, truncated)."""
    diff = "".join(difflib.unified_diff(
        (old_text or "").splitlines(keepends=True), (new_text or "").splitlines(keepends=True),
        fromfile=from_label, tofile=to_label, n=2))
    if len(diff) > max_chars:
        return diff[:max_chars], True
    return diff, False

