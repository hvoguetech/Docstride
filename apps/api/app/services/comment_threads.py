"""Which comments still need resolving before a document can be approved.

The gate counts the same threads the Comments panel shows as open, so "0 open" in the panel and the
approval check always agree:

* threads, not messages — only top-level comments carry a resolved flag (resolving a thread does not
  touch its replies), so replies are never counted;
* the current version's threads — a thread belongs to the version it was made on
  (``revision_number``); threads on older versions are hidden in the panel and can't be resolved
  there, so they don't block. A thread with no version recorded (older data) always counts.
"""

from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models.document import Document, DocumentComment, DocumentRevision


def current_revision_number(db: Session, doc: Document):
    if not doc.current_revision_id:
        return None
    return db.query(DocumentRevision.revision_number).filter(
        DocumentRevision.id == doc.current_revision_id).scalar()


def open_threads_query(db: Session, doc: Document):
    q = db.query(DocumentComment).filter(
        DocumentComment.document_id == doc.id,
        DocumentComment.parent_comment_id.is_(None),
        DocumentComment.resolved.is_(False),
    )
    rev = current_revision_number(db, doc)
    if rev is not None:
        q = q.filter(or_(DocumentComment.revision_number.is_(None), DocumentComment.revision_number == rev))
    return q


def open_thread_count(db: Session, doc: Document) -> int:
    return open_threads_query(db, doc).count()
