"""Time in status for one issue (the hover card on the issues table).

GET /repos/{owner}/{repo}/issues/{number}/time-in-status
    {"items": [{"status": "open", "seconds": 7200, "current": false}, …]}  — total per status, first entered first.

Anyone who can open the issue can read it.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.issue import Issue
from ..models.user import User
from ..services.issue_status import time_in_status

router = APIRouter()


@router.get("")
async def get_time_in_status(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    from .issues import get_repository_or_404
    repository = get_repository_or_404(owner, repo, db, current_user)
    issue = db.query(Issue).filter(Issue.repository_id == repository.id, Issue.number == number).first()
    if issue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    return {"items": time_in_status(db, issue)}
