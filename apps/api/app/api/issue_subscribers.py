"""Subscribers of an issue (services/issue_subscribers.py).

GET    /repos/{owner}/{repo}/issues/{number}/subscribers            who is subscribed, and whether you are
POST   /repos/{owner}/{repo}/issues/{number}/subscribers            subscribe yourself, or {"user_id"} someone else
DELETE /repos/{owner}/{repo}/issues/{number}/subscribers/{user_id}  unsubscribe someone ("me" for yourself)

Anyone who can open the issue can add or remove subscribers (people only; agents aren't subscribed). Someone
added by another person gets a notification saying so.
"""
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.actors import is_agent_account, require_human
from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.issue import Issue
from ..models.user import User
from ..services import issue_subscribers as svc

router = APIRouter()


class SubscriberIn(BaseModel):
    user_id: Optional[uuid.UUID] = None   # omit to subscribe yourself


def _issue(owner: str, repo: str, number: int, db: Session, user: User):
    from .issues import get_repository_or_404
    repository = get_repository_or_404(owner, repo, db, user)
    issue = db.query(Issue).filter(Issue.repository_id == repository.id, Issue.number == number).first()
    if issue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    return repository, issue


def _payload(db: Session, issue, user: User) -> dict:
    rows = svc.subscribers(db, issue.id)
    return {
        "subscribers": [{
            "user_id": str(s.user_id),
            "username": s.user.username if s.user else None,
            "avatar_url": getattr(s.user, "avatar_url", None),
            "reason": s.reason,
            "added_by": s.added_by.username if s.added_by else None,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        } for s in rows],
        "subscribed": any(s.user_id == user.id for s in rows),
    }


@router.get("")
async def list_subscribers(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    _, issue = _issue(owner, repo, number, db, current_user)
    return _payload(db, issue, current_user)


@router.post("")
async def add_subscriber(owner: str, repo: str, number: int, data: Optional[SubscriberIn] = None,
                         db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> Any:
    require_human(current_user, "Only a person can change subscribers")
    repository, issue = _issue(owner, repo, number, db, current_user)
    target_id = data.user_id if data and data.user_id else current_user.id
    if target_id == current_user.id:
        svc.subscribe(db, issue, current_user, "manual", added_by=current_user)
    else:
        from .repositories import member_users
        target = next((u for u in member_users(db, repository) if u.id == target_id), None)
        if target is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="That person isn't a member of this repository")
        if is_agent_account(target):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="Agents can't be subscribed")
        if svc.subscribe(db, issue, target, "manual", added_by=current_user) is not None:
            from ..services.notifications import store_notification
            store_notification(db, target.id, "issue_subscribed",
                               f"{current_user.username} subscribed you to #{issue.number} {issue.title}",
                               {**svc._ref(issue), "kind": "subscribed",
                                "actor": {"id": str(current_user.id), "username": current_user.username}})
    db.commit()
    return _payload(db, issue, current_user)


@router.delete("/{user_id}")
async def remove_subscriber(owner: str, repo: str, number: int, user_id: str, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)) -> Any:
    require_human(current_user, "Only a person can change subscribers")
    _, issue = _issue(owner, repo, number, db, current_user)
    if user_id == "me":
        uid = current_user.id
    else:
        try:
            uid = uuid.UUID(user_id)
        except ValueError:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Not a user id")
    svc.unsubscribe(db, issue, uid)
    db.commit()
    return _payload(db, issue, current_user)
