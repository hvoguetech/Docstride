"""Cross-repo review inbox routes.

The per-document review actions (request, approve, comment) live in
``documents.py`` and are scoped to ``/repos/{owner}/{repo}/documents``.
This router surfaces the reviewer's inbox: every ``DocumentReview`` assigned
to the current user across all repositories, so they can triage from one place.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session, aliased

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.repository import Repository
from ..models.document import Document, DocumentReview, DocumentComment

router = APIRouter()


@router.get("")
async def list_my_reviews(
    status: Optional[str] = Query(
        None,
        description="Filter by review status: pending, approved, changes_requested",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List every review assigned to the current user, across all repositories.

    Each item carries enough context to render an inbox row and link straight
    to the document editor (which hosts the approve / comment workflow):
    document title, owning repo (owner/name), the doc author, the reviewed
    revision, and a count of unresolved comments on the document.
    """
    owner_user = aliased(User)

    query = (
        db.query(DocumentReview, Document, Repository, owner_user.username)
        .join(Document, DocumentReview.document_id == Document.id)
        .join(Repository, Document.repository_id == Repository.id)
        .join(owner_user, Repository.owner_id == owner_user.id)
        .filter(DocumentReview.reviewer_id == current_user.id)
    )

    if status:
        query = query.filter(DocumentReview.status == status)

    rows = query.order_by(DocumentReview.created_at.desc()).all()

    document_ids = {doc.id for _, doc, _, _ in rows}
    open_comment_counts: dict = {}
    if document_ids:
        counts = (
            db.query(
                DocumentComment.document_id,
                func.count(DocumentComment.id),
            )
            .filter(
                DocumentComment.document_id.in_(document_ids),
                DocumentComment.resolved.is_(False),
            )
            .group_by(DocumentComment.document_id)
            .all()
        )
        open_comment_counts = {doc_id: count for doc_id, count in counts}

    # Username lookup: prefer the recorded requester; fall back to the doc
    # author for reviews created before requested_by_id existed.
    user_ids = {doc.author_id for _, doc, _, _ in rows if doc.author_id}
    user_ids |= {r.requested_by_id for r, _, _, _ in rows if r.requested_by_id}
    usernames: dict = {}
    if user_ids:
        for user in db.query(User).filter(User.id.in_(user_ids)).all():
            usernames[user.id] = user.username

    reviews = []
    for review, document, repository, owner_username in rows:
        review_status = (
            review.status.value if hasattr(review.status, "value") else str(review.status)
        )
        reviews.append({
            "id": str(review.id),
            "document_id": str(document.id),
            "document_title": document.title,
            "owner": owner_username,
            "repo": repository.name,
            "requested_by": usernames.get(review.requested_by_id)
            or usernames.get(document.author_id),
            "requested_at": str(review.created_at),
            "status": review_status,
            "doc_review_status": document.review_status,
            "revision_number": review.revision_number,
            "open_comments": open_comment_counts.get(document.id, 0),
        })

    pending = sum(1 for r in reviews if r["status"] == "pending")
    return {
        "reviews": reviews,
        "total": len(reviews),
        "pending": pending,
    }
