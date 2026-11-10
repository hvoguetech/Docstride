"""Feedback types of a workspace (docs/agent-loop-plan.md, step 5 follow-up).

GET    /workspaces/{slug}/feedback-types          every member: the types (hidden ones flagged), what each does,
                                                  how many notes use it, and whether the caller can change them
POST   /workspaces/{slug}/feedback-types          owner / admin (people only): add a type
PATCH  /workspaces/{slug}/feedback-types/{key}    owner / admin: rename, recolour, change behaviours, hide / show
DELETE /workspaces/{slug}/feedback-types/{key}    owner / admin: delete a custom type no note has used

Changes run one at a time per workspace (the ``feedback_types:{workspace}`` lock), so two admins can't add
the same key at once.
"""
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.actors import is_agent_account, require_human
from ..core.database import get_db
from ..core.issue_lock import lock_key
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace
from ..services import feedback_types as svc
from .tracks import _is_manager, _member_ws, _ws

router = APIRouter()


class TypeIn(BaseModel):
    key: str = Field(..., min_length=1, max_length=16, description="A short slug (a–z, 0–9, _); what notes store")
    label: str = Field(..., min_length=1, max_length=40)
    color: str = Field("grey", description="red | amber | grey | blue | green | purple")
    sends_back: Optional[bool] = Field(None, description="A person's note of this type sends the work back")
    blocks_closing: Optional[bool] = None
    person_only_drop: Optional[bool] = None
    counts_in_live: Optional[bool] = None


class TypePatch(BaseModel):
    label: Optional[str] = Field(None, min_length=1, max_length=40)
    color: Optional[str] = None
    hidden: Optional[bool] = None
    sends_back: Optional[bool] = None
    blocks_closing: Optional[bool] = None
    person_only_drop: Optional[bool] = None
    counts_in_live: Optional[bool] = None


def _manager_ws(slug: str, db: Session, user: User) -> Workspace:
    require_human(user, "Only a person can change feedback types")
    ws = _ws(slug, db)
    if not _is_manager(ws, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner or an admin can change feedback types")
    return ws


def _payload(db: Session, ws: Workspace, user: User) -> dict:
    return {"types": svc.list_payload(db, ws.id),
            "can_manage": bool(_is_manager(ws, user) and not is_agent_account(user))}


@router.get("")
async def list_types(slug: str, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    return _payload(db, _member_ws(slug, db, current_user), current_user)


@router.post("", status_code=201)
async def add_type(slug: str, data: TypeIn, db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user)) -> Any:
    ws = _manager_ws(slug, db, current_user)
    await lock_key(db, f"feedback_types:{ws.id}", "the feedback types")
    svc.create(db, ws.id, **data.model_dump())
    db.commit()
    return _payload(db, ws, current_user)


@router.patch("/{key}")
async def edit_type(slug: str, key: str, data: TypePatch, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user)) -> Any:
    ws = _manager_ws(slug, db, current_user)
    await lock_key(db, f"feedback_types:{ws.id}", "the feedback types")
    svc.update(db, ws.id, key, **data.model_dump(exclude_unset=True))
    db.commit()
    return _payload(db, ws, current_user)


@router.delete("/{key}")
async def delete_type(slug: str, key: str, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)) -> Any:
    ws = _manager_ws(slug, db, current_user)
    await lock_key(db, f"feedback_types:{ws.id}", "the feedback types")
    svc.delete(db, ws.id, key)
    db.commit()
    return _payload(db, ws, current_user)
