"""Statuses of a repository (see ``services/repo_statuses.py``).

GET    /repos/{owner}/{repo}/statuses               anyone with access: statuses in board order, hidden ones
                                                    flagged, issue counts, and whether the caller can change them
POST   /repos/{owner}/{repo}/statuses               owner / admin: add a custom status (before Closed)
PATCH  /repos/{owner}/{repo}/statuses/{key}         owner / admin: rename / recolour a custom status, hide / show
PUT    /repos/{owner}/{repo}/statuses/order         owner / admin: reorder (To do first, Closed last)
DELETE /repos/{owner}/{repo}/statuses/{key}?move_to=  owner / admin: delete a custom status

Changes run one at a time per repository (the ``statuses:{repo}`` lock).
"""
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.issue_lock import lock_key
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..services import repo_statuses as svc

router = APIRouter()


class StatusIn(BaseModel):
    label: str = Field(..., min_length=1, max_length=40)
    color: str = Field("grey", description="grey | blue | amber | red | purple | green | teal | pink | orange")


class StatusPatch(BaseModel):
    label: Optional[str] = Field(None, min_length=1, max_length=40)
    color: Optional[str] = None
    hidden: Optional[bool] = None


class StatusOrder(BaseModel):
    keys: List[str]


def _repo(owner: str, repo: str, db: Session, user: User):
    from .issues import get_repository_or_404
    return get_repository_or_404(owner, repo, db, user)


def _payload(db: Session, repository, user: User) -> dict:
    return {"statuses": svc.list_payload(db, repository),
            "can_manage": svc.can_manage(db, repository, user)}


async def _managed(owner: str, repo: str, db: Session, user: User):
    repository = _repo(owner, repo, db, user)
    svc.require_manager(db, repository, user)
    await lock_key(db, f"statuses:{repository.id}", "the statuses")
    return repository


@router.get("")
async def list_statuses(owner: str, repo: str, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    repository = _repo(owner, repo, db, current_user)
    out = _payload(db, repository, current_user)
    db.commit()    # keep the predefined rows created on first read
    return out


@router.post("", status_code=201)
async def add_status(owner: str, repo: str, data: StatusIn, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user)) -> Any:
    repository = await _managed(owner, repo, db, current_user)
    svc.create(db, repository, data.label, data.color)
    db.commit()
    return _payload(db, repository, current_user)


@router.put("/order")
async def reorder_statuses(owner: str, repo: str, data: StatusOrder, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user)) -> Any:
    repository = await _managed(owner, repo, db, current_user)
    svc.reorder(db, repository, data.keys)
    db.commit()
    return _payload(db, repository, current_user)


@router.patch("/{key}")
async def update_status(owner: str, repo: str, key: str, data: StatusPatch, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)) -> Any:
    repository = await _managed(owner, repo, db, current_user)
    svc.update(db, repository, key, label=data.label, color=data.color, hidden=data.hidden)
    db.commit()
    return _payload(db, repository, current_user)


@router.delete("/{key}")
async def delete_status(owner: str, repo: str, key: str, move_to: Optional[str] = Query(None),
                        db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)) -> Any:
    repository = await _managed(owner, repo, db, current_user)
    moved = svc.delete(db, repository, key, move_to, current_user)
    db.commit()
    return {**_payload(db, repository, current_user), "moved": moved}
