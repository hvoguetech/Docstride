"""Which comments still need resolving before a document can be approved.

The gate counts the same threads the Comments panel shows as open, so "0 open" in the panel and the
approval check always agree:

* threads, not messages — only top-level comments carry a resolved flag (resolving a thread does not
  touch its replies), so replies are never counted;
* the current version's threads — a thread belongs to the version it was made on
  (``revision_number``); threads on older versions are hidden in the panel and can't be resolved
  there, so they don't block. A thread with no version recorded (older data) always counts;
* submitted threads only — a ``pending`` comment (collected for a batch review, not yet submitted)
  is a private draft of its author's, so it neither shows to others nor blocks approval.

The batch-review helpers live here too: :func:`visible_to` hides other people's pending comments
and :func:`submit_review_batch` sends a reviewer's pending comments together.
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
        DocumentComment.pending.is_(False),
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
            DocumentComment.pending.is_(False),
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


def visible_to(query, user):
    """Narrow a DocumentComment query to what ``user`` may see: every submitted comment plus their
    OWN pending ones (other people's unsent review comments stay private)."""
    return query.filter(or_(DocumentComment.pending.is_(False), DocumentComment.author_id == user.id))


def submit_review_batch(db: Session, doc: Document, user, summary: str | None = None,
                        revision_number: int | None = None):
    """Send ``user``'s pending comments on ``doc`` as ONE review: clear ``pending`` and stamp them all
    with a shared ``batch_id``. An optional ``summary`` becomes a document-level comment in the same
    batch (the review's overall note). Does not commit; the caller commits, then syncs @mentions
    for the returned comments (pending comments notified nobody when they were written).

    Returns ``(batch_id, comments)``. Raises ``ValueError`` when there is nothing to submit."""
    import uuid

    pending = (db.query(DocumentComment)
               .filter(DocumentComment.document_id == doc.id,
                       DocumentComment.author_id == user.id,
                       DocumentComment.pending.is_(True))
               .order_by(DocumentComment.created_at).all())
    summary = (summary or "").strip()
    if not pending and not summary:
        raise ValueError("No pending review comments to submit. Use 'Add to review' on a comment first.")
    from datetime import datetime, timezone

    batch_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    for c in pending:
        c.pending = False
        c.batch_id = batch_id
        c.submitted_at = now
    if summary:
        note = DocumentComment(
            document_id=doc.id, author_id=user.id, body=summary, batch_id=batch_id, pending=False,
            submitted_at=now,
            revision_number=revision_number if revision_number is not None else current_revision_number(db, doc),
        )
        db.add(note)
        pending.append(note)
    db.flush()
    return batch_id, pending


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
