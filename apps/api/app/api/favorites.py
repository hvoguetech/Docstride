"""Favourites — the issues and projects a person starred (the sidebar's Favourites section).

GET    /favorites                      your favourites, in your order (only ones you can still open)
POST   /favorites                      {"kind": "issue", "owner", "repo", "number"} or {"kind": "repository", "owner", "repo"}
                                       or {"kind": "view", "owner", "repo", "view_id"}
                                       — star it (starring again is a no-op)
DELETE /favorites/{id}                 un-star
PUT    /favorites/order                {"ids": [...]} — your new order

Personal: each person sees and changes only their own.
"""
import uuid
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.access import ensure_repo_access
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.issue import Issue
from ..models.repository import Repository
from ..models.repository_status import RepositoryStatus
from ..models.saved_view import SavedView
from ..models.user import User
from ..models.user_favorite import UserFavorite

router = APIRouter()


class FavoriteIn(BaseModel):
    kind: str
    owner: str
    repo: str
    number: Optional[int] = None
    view_id: Optional[uuid.UUID] = None


class OrderIn(BaseModel):
    ids: List[str]


def _can_open(db: Session, repository: Repository, user: User) -> bool:
    try:
        ensure_repo_access(repository, user, db)
        return True
    except HTTPException:
        return False


def _out(db: Session, f: UserFavorite) -> dict:
    repo = f.repository
    owner = repo.owner.username if repo is not None and repo.owner is not None else None
    item: dict = {"id": str(f.id), "kind": f.kind, "position": f.position,
                  "repository": {"owner": owner, "name": repo.name if repo else None, "identifier": repo.identifier if repo else None}}
    if f.kind == "view" and f.view is not None:
        item["view"] = {"id": str(f.view.id), "name": f.view.name}
    if f.kind == "issue" and f.issue is not None:
        i = f.issue
        state = getattr(i.state, "value", i.state)
        key = "closed" if state == "closed" else (i.status or "open")
        st = (db.query(RepositoryStatus)
              .filter(RepositoryStatus.repository_id == i.repository_id, RepositoryStatus.key == key).first())
        item["issue"] = {"number": i.number, "identifier": i.identifier, "title": i.title, "state": state, "status": key,
                         "status_label": st.label if st else None, "status_color": st.color if st else None,
                         "status_predefined": st.predefined if st else True}
    return item


@router.get("")
async def list_favorites(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> Any:
    rows = (db.query(UserFavorite).filter(UserFavorite.user_id == current_user.id)
            .order_by(UserFavorite.position, UserFavorite.created_at).all())
    seen: dict = {}
    out = []
    for f in rows:
        if f.repository is None or (f.kind == "issue" and f.issue is None) or (
                f.kind == "view" and (f.view is None or (f.view.owner_id != current_user.id and not f.view.shared))):
            continue
        ok = seen.get(f.repository_id)
        if ok is None:
            ok = seen[f.repository_id] = _can_open(db, f.repository, current_user)
        if ok:
            out.append(_out(db, f))
    return {"favorites": out}


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_favorite(data: FavoriteIn, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)) -> Any:
    from .issues import get_repository_or_404
    if data.kind not in ("issue", "repository", "view"):
        raise HTTPException(status_code=422, detail="kind must be 'issue', 'repository' or 'view'")
    repository = get_repository_or_404(data.owner, data.repo, db, current_user)
    q = db.query(UserFavorite).filter(UserFavorite.user_id == current_user.id, UserFavorite.kind == data.kind)
    issue = view = None
    if data.kind == "view":
        view = db.query(SavedView).filter(SavedView.id == data.view_id,
                                          SavedView.repository_id == repository.id).first()
        if view is None or (view.owner_id != current_user.id and not view.shared):
            raise HTTPException(status_code=404, detail="View not found")
        existing = q.filter(UserFavorite.view_id == view.id).first()
    elif data.kind == "issue":
        if data.number is None:
            raise HTTPException(status_code=422, detail="number is required for an issue")
        issue = db.query(Issue).filter(Issue.repository_id == repository.id, Issue.number == data.number).first()
        if issue is None:
            raise HTTPException(status_code=404, detail="Issue not found")
        existing = q.filter(UserFavorite.issue_id == issue.id).first()
    else:
        existing = q.filter(UserFavorite.repository_id == repository.id).first()
    if existing is not None:
        return _out(db, existing)
    top = (db.query(func.max(UserFavorite.position)).filter(UserFavorite.user_id == current_user.id).scalar())
    f = UserFavorite(user_id=current_user.id, kind=data.kind, repository_id=repository.id,
                     issue_id=issue.id if issue else None,
                     view_id=view.id if view else None, position=(top or 0) + 1)
    db.add(f)
    db.commit()
    db.refresh(f)
    return _out(db, f)


@router.put("/order")
async def reorder_favorites(data: OrderIn, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)) -> Any:
    mine = {str(f.id): f for f in db.query(UserFavorite).filter(UserFavorite.user_id == current_user.id)}
    pos = 1
    for fid in data.ids:
        f = mine.pop(fid, None)
        if f is not None:
            f.position = pos
            pos += 1
    for f in sorted(mine.values(), key=lambda x: x.position):   # anything not listed keeps its order, after
        f.position = pos
        pos += 1
    db.commit()
    return {"ok": True}


@router.delete("/{favorite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_favorite(favorite_id: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)) -> None:
    f = (db.query(UserFavorite)
         .filter(UserFavorite.id == favorite_id, UserFavorite.user_id == current_user.id).first())
    if f is None:
        raise HTTPException(status_code=404, detail="Favourite not found")
    db.delete(f)
    db.commit()
