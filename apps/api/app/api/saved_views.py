"""Saved views of a project's issues.

GET    /repos/{owner}/{repo}/views            your views, plus the ones others shared
POST   /repos/{owner}/{repo}/views            {"name", "filters", "shared"}
PATCH  /repos/{owner}/{repo}/views/{id}       rename, re-share or replace the filters (its creator only)
DELETE /repos/{owner}/{repo}/views/{id}       its creator only

A view stores filters, not issues, so each person sees the matching issues at the time they open it.
"Assigned to me" is kept as such, so a shared "My open bugs" shows every reader their own.
"""
import uuid
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.saved_view import SavedView
from ..models.user import User
from ..models.user_favorite import UserFavorite
from .issues import get_repository_or_404

router = APIRouter()


class ViewFilters(BaseModel):
    """What the issues list can filter on. Anything left out means "no filter"."""
    model_config = ConfigDict(extra="forbid")

    state: Literal["open", "closed", "all"] = "open"
    mode: Optional[Literal["ready", "devdone"]] = None
    involvement: Literal["all", "assigned", "created", "subscribed"] = "all"
    search: str = Field("", max_length=200)
    label: Optional[str] = Field(None, max_length=50)
    assignee: Optional[str] = Field(None, max_length=100)
    milestone: Optional[str] = Field(None, max_length=255)
    release: Optional[str] = Field(None, max_length=64)    # a release id, or "__backlog__"
    type: Optional[str] = Field(None, max_length=20)
    status: Optional[str] = Field(None, max_length=20)
    due: Optional[Literal["overdue", "week", "none"]] = None
    layout: Optional[Literal["table", "cards", "board"]] = None


def _clean_name(v: Optional[str]) -> Optional[str]:
    if v is None:
        return v
    if not v.strip():
        raise ValueError("Give the view a name")
    return v.strip()


class ViewIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    filters: ViewFilters = ViewFilters()
    shared: bool = False

    _v_name = field_validator("name")(_clean_name)


class ViewPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=80)
    filters: Optional[ViewFilters] = None
    shared: Optional[bool] = None

    _v_name = field_validator("name")(_clean_name)


def _out(v: SavedView, user: User) -> dict:
    return {"id": str(v.id), "name": v.name, "filters": v.filters, "shared": v.shared,
            "mine": v.owner_id == user.id, "owner": v.owner.username if v.owner else None}


def _own(db: Session, repository_id, view_id: uuid.UUID, user: User) -> SavedView:
    v = db.query(SavedView).filter(SavedView.id == view_id, SavedView.repository_id == repository_id).first()
    if v is None or (v.owner_id != user.id and not v.shared):   # someone's private view doesn't exist to you
        raise HTTPException(status_code=404, detail="View not found")
    if v.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Only the person who made this view can change it")
    return v


@router.get("")
async def list_views(owner: str, repo: str, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user)) -> Any:
    repository = get_repository_or_404(owner, repo, db, current_user)
    rows = (db.query(SavedView)
            .filter(SavedView.repository_id == repository.id,
                    or_(SavedView.owner_id == current_user.id, SavedView.shared.is_(True)))
            .order_by(func.lower(SavedView.name)).all())
    return {"views": [_out(v, current_user) for v in rows]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_view(owner: str, repo: str, data: ViewIn, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)) -> Any:
    repository = get_repository_or_404(owner, repo, db, current_user)
    v = SavedView(repository_id=repository.id, owner_id=current_user.id, name=data.name,
                  filters=data.filters.model_dump(), shared=data.shared)
    db.add(v)
    db.commit()
    db.refresh(v)
    return _out(v, current_user)


@router.patch("/{view_id}")
async def update_view(owner: str, repo: str, view_id: uuid.UUID, data: ViewPatch, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)) -> Any:
    repository = get_repository_or_404(owner, repo, db, current_user)
    v = _own(db, repository.id, view_id, current_user)
    if data.name is not None:
        v.name = data.name
    if data.filters is not None:
        v.filters = data.filters.model_dump()
    if data.shared is not None:
        v.shared = data.shared
        if not data.shared:   # others lose it from their sidebars too
            db.query(UserFavorite).filter(UserFavorite.view_id == v.id,
                                          UserFavorite.user_id != v.owner_id).delete()
    db.commit()
    db.refresh(v)
    return _out(v, current_user)


@router.delete("/{view_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_view(owner: str, repo: str, view_id: uuid.UUID, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)) -> None:
    repository = get_repository_or_404(owner, repo, db, current_user)
    db.delete(_own(db, repository.id, view_id, current_user))
    db.commit()
