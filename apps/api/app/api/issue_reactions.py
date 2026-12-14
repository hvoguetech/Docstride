"""Emoji reactions on an issue.

GET  /repos/{owner}/{repo}/issues/{number}/reactions   the reactions: [{emoji, count, mine, users}] (first used first)
POST /repos/{owner}/{repo}/issues/{number}/reactions   {"emoji"}: add yours, or remove it if you already reacted with it

Anyone who can open the issue can react (people and agents).
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.issue import Issue
from ..models.issue_reaction import IssueReaction
from ..models.user import User

router = APIRouter()


class ReactionIn(BaseModel):
    emoji: str = Field(..., min_length=1, max_length=32)


def _issue(owner: str, repo: str, number: int, db: Session, user: User) -> Issue:
    from .issues import get_repository_or_404
    repository = get_repository_or_404(owner, repo, db, user)
    issue = db.query(Issue).filter(Issue.repository_id == repository.id, Issue.number == number).first()
    if issue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    return issue


def _payload(db: Session, issue: Issue, user: User) -> dict:
    rows = (db.query(IssueReaction).filter(IssueReaction.issue_id == issue.id)
            .order_by(IssueReaction.created_at).all())
    out: dict[str, dict] = {}
    for r in rows:
        e = out.setdefault(r.emoji, {"emoji": r.emoji, "count": 0, "mine": False, "users": []})
        e["count"] += 1
        e["mine"] = e["mine"] or r.user_id == user.id
        if r.user is not None:
            e["users"].append(r.user.username)
    return {"reactions": list(out.values())}


@router.get("")
async def list_reactions(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    return _payload(db, _issue(owner, repo, number, db, current_user), current_user)


@router.post("")
async def toggle_reaction(owner: str, repo: str, number: int, data: ReactionIn, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    issue = _issue(owner, repo, number, db, current_user)
    emoji = data.emoji.strip()
    if not emoji or any(c.isalnum() and c.isascii() for c in emoji):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Send one emoji")
    existing = (db.query(IssueReaction)
                .filter(IssueReaction.issue_id == issue.id, IssueReaction.user_id == current_user.id,
                        IssueReaction.emoji == emoji).first())
    if existing is not None:
        db.delete(existing)
    else:
        db.add(IssueReaction(issue_id=issue.id, user_id=current_user.id, emoji=emoji))
    db.commit()
    return _payload(db, issue, current_user)
