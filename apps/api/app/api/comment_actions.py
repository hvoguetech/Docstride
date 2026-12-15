"""One comment's actions: delete it, react to it.

DELETE /repos/{owner}/{repo}/issues/{number}/comments/{comment_id}             delete (its replies go with it)
POST   /repos/{owner}/{repo}/issues/{number}/comments/{comment_id}/reactions   {"emoji"}: add yours, or remove it
                                                                               if you already reacted with it

Delete: the comment's author, or a workspace owner or admin. React: anyone who can open the issue.
Replies are made with POST …/comments and a ``parent_id``.
"""
import uuid
from typing import Any, Iterable

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.comment_reaction import CommentReaction
from ..models.issue import Comment, Issue
from ..models.user import User
from ..services import repo_statuses

router = APIRouter()


class ReactionIn(BaseModel):
    emoji: str = Field(..., min_length=1, max_length=32)


def reactions_by_comment(db: Session, comment_ids: Iterable, user: User) -> dict:
    """{comment_id: [{emoji, count, mine, users}]} — first used first."""
    ids = list(comment_ids)
    if not ids:
        return {}
    rows = (db.query(CommentReaction).filter(CommentReaction.comment_id.in_(ids))
            .order_by(CommentReaction.created_at).all())
    out: dict = {}
    for r in rows:
        per = out.setdefault(r.comment_id, {})
        e = per.setdefault(r.emoji, {"emoji": r.emoji, "count": 0, "mine": False, "users": []})
        e["count"] += 1
        e["mine"] = e["mine"] or r.user_id == user.id
        if r.user is not None:
            e["users"].append(r.user.username)
    return {cid: list(per.values()) for cid, per in out.items()}


def _comment(owner: str, repo: str, number: int, comment_id: uuid.UUID, db: Session, user: User):
    from .issues import get_repository_or_404
    repository = get_repository_or_404(owner, repo, db, user)
    issue = db.query(Issue).filter(Issue.repository_id == repository.id, Issue.number == number).first()
    if issue is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    comment = db.query(Comment).filter(Comment.id == comment_id, Comment.issue_id == issue.id).first()
    if comment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")
    return repository, comment


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(owner: str, repo: str, number: int, comment_id: uuid.UUID, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)) -> None:
    repository, comment = _comment(owner, repo, number, comment_id, db, current_user)
    if not (comment.author_id == current_user.id or repo_statuses.can_manage(db, repository, current_user)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the person who wrote this comment, or a workspace owner or admin, can delete it.")
    cid = comment.id
    db.expunge(comment)
    db.query(Comment).filter(Comment.id == cid).delete(synchronize_session=False)
    db.commit()
    return None


@router.post("/reactions")
async def toggle_comment_reaction(owner: str, repo: str, number: int, comment_id: uuid.UUID, data: ReactionIn,
                                  db: Session = Depends(get_db),
                                  current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    _repository, comment = _comment(owner, repo, number, comment_id, db, current_user)
    emoji = data.emoji.strip()
    if not emoji or any(c.isalnum() and c.isascii() for c in emoji):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Send one emoji")
    existing = (db.query(CommentReaction)
                .filter(CommentReaction.comment_id == comment.id, CommentReaction.user_id == current_user.id,
                        CommentReaction.emoji == emoji).first())
    if existing is not None:
        db.delete(existing)
    else:
        db.add(CommentReaction(comment_id=comment.id, user_id=current_user.id, emoji=emoji))
    db.commit()
    return {"reactions": reactions_by_comment(db, [comment.id], current_user).get(comment.id, [])}
