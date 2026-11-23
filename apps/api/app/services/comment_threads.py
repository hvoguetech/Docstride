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

from sqlalchemy import func, or_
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


def open_thread_counts(db: Session, document_ids) -> dict:
    """Open-thread count per document for many documents in one query — the same rule as
    :func:`open_thread_count` (top-level, unresolved, on the current version or with no version).
    Documents with no open threads are absent from the result."""
    ids = list(document_ids)
    if not ids:
        return {}
    rows = (
        db.query(DocumentComment.document_id, func.count(DocumentComment.id))
        .join(Document, Document.id == DocumentComment.document_id)
        .outerjoin(DocumentRevision, DocumentRevision.id == Document.current_revision_id)
        .filter(
            DocumentComment.document_id.in_(ids),
            DocumentComment.parent_comment_id.is_(None),
            DocumentComment.resolved.is_(False),
            or_(
                DocumentComment.revision_number.is_(None),
                DocumentRevision.revision_number.is_(None),
                DocumentComment.revision_number == DocumentRevision.revision_number,
            ),
        )
        .group_by(DocumentComment.document_id)
        .all()
    )
    return {doc_id: count for doc_id, count in rows}


def open_thread_ids(db: Session, doc: Document) -> set[str]:
    """Ids of the threads that block approval — the same set :func:`open_thread_count` counts."""
    return {str(row.id) for row in open_threads_query(db, doc).with_entities(DocumentComment.id)}


def apply_resolved(comment: DocumentComment, resolved, user) -> None:
    """Resolve or reopen a comment. ``resolved=None`` flips it (the web panel's toggle); True/False
    sets it, so a retried call can't undo itself. Setting the state it already has changes nothing."""
    from datetime import datetime, timezone

    target = (not comment.resolved) if resolved is None else bool(resolved)
    if target == bool(comment.resolved):
        return
    comment.resolved = target
    if target:
        comment.resolved_by_id = user.id
        comment.resolved_at = datetime.now(timezone.utc)
    else:
        comment.resolved_by_id = None
        comment.resolved_at = None
