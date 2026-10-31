"""Agent changes — review and undo agent work (docs/agent-readiness-plan.md, M2).
Mounted at /workspaces/{slug}/agent-changes.

Any workspace member sees the feed for the projects they can access. Undo is human-only (gated in the
service). The "agent edits land as drafts" setting is owner/admin only."""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.access import accessible_repo_ids_for_user
from ..core.actors import require_human
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.repository import Repository
from ..models.user import User
from ..models.workspace import Workspace
from ..rbac.enforcer import get_user_roles
from ..services import agent_changes

router = APIRouter()


def _ws(slug: str, db: Session, user: User) -> Workspace:
    from .workspace_scoped import get_workspace_or_404
    return get_workspace_or_404(slug, db, user)


def _repo_ids(db: Session, ws: Workspace, user: User) -> list:
    mine = accessible_repo_ids_for_user(db, user)
    return [rid for (rid,) in db.query(Repository.id).filter(Repository.workspace_id == ws.id).all() if rid in mine]


@router.get("")
async def list_agent_changes(slug: str, repository_id: Optional[str] = Query(None), agent: Optional[str] = Query(None),
                             kind: Optional[str] = Query(None, description="issue | document"),
                             since: Optional[datetime] = Query(None), limit: int = Query(100, le=500),
                             include_routine: bool = Query(False, description="Also list bookkeeping events (created, plan updated…)"),
                             db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Changes agents made in this workspace's projects, newest first, plus pending agent drafts."""
    ws = _ws(slug, db, current_user)
    out = agent_changes.list_changes(db, _repo_ids(db, ws, current_user), repository_id=repository_id,
                                     agent=agent, kind=kind, since=since, limit=limit,
                                     include_routine=include_routine)
    out["agent_edits_as_drafts"] = bool(ws.agent_edits_as_drafts)
    return out


@router.post("/{event_id}/undo")
async def undo_agent_change(slug: str, event_id: str, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    """Revert one issue change (people only)."""
    ws = _ws(slug, db, current_user)
    from ..models.issue_event import IssueEvent
    ev = db.query(IssueEvent).filter(IssueEvent.id == event_id).first()
    if ev is None or ev.repository_id not in _repo_ids(db, ws, current_user):
        raise HTTPException(status_code=404, detail="Change not found")
    return agent_changes.undo(db, event_id, current_user)


@router.get("/live")
async def agents_live(slug: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Agents live (agent-readiness M6): every active agent and what it's on, questions waiting on you,
    work handed off for review, and what shipped in the last day — across the projects you can see."""
    ws = _ws(slug, db, current_user)
    from ..services import agent_live
    return agent_live.live(db, _repo_ids(db, ws, current_user), current_user)


class SettingsIn(BaseModel):
    agent_edits_as_drafts: bool


@router.put("/settings")
async def update_settings(slug: str, data: SettingsIn, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    """Owner/admin: make agent document edits land as drafts that only a person may publish."""
    require_human(current_user, "Only a person can change agent policy")
    ws = _ws(slug, db, current_user)
    if ws.owner_id != current_user.id and "admin" not in (get_user_roles(current_user.username, slug) or []):
        raise HTTPException(status_code=403, detail="Only the workspace owner or an admin can change this")
    ws.agent_edits_as_drafts = data.agent_edits_as_drafts
    db.commit()
    return {"agent_edits_as_drafts": ws.agent_edits_as_drafts}
