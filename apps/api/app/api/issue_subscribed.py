"""Which issues in a repository the current user is subscribed to (the Issues page's "Subscribed" tab).

GET /repos/{owner}/{repo}/subscribed-issues
    {"numbers": [3, 8, 9]}  — issue numbers, any state.

Anyone who can open the repository can read their own list.
"""
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.issue import Issue
from ..models.issue_subscriber import IssueSubscriber
from ..models.user import User

router = APIRouter()


@router.get("")
async def list_subscribed_issues(owner: str, repo: str, db: Session = Depends(get_db),
                                 current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    from .issues import get_repository_or_404
    repository = get_repository_or_404(owner, repo, db, current_user)
    rows = (
        db.query(Issue.number)
        .join(IssueSubscriber, IssueSubscriber.issue_id == Issue.id)
        .filter(Issue.repository_id == repository.id, IssueSubscriber.user_id == current_user.id)
        .order_by(Issue.number)
        .all()
    )
    return {"numbers": [n for (n,) in rows]}
