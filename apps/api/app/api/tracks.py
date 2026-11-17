"""Tracks and phases API (docs/agent-loop-plan.md, step 1; hierarchy §2.3, phase 2).

* ``ws_tracks_router``   (``/workspaces/{slug}/tracks``) — list (members) and manage (owner / admin, people
  only) the workspace's tracks and each track's phases.
* ``repo_track_router``  (``/repos/{owner}/{repo}``) — the project's default track.
* ``issue_phases_router`` (``/repos/{owner}/{repo}/issues``) — an issue's phases in effect, its track and its
  phase override. Changing them is for people (agents are refused); a lead agent sets them on subtasks it
  creates through ``create_subtasks``.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.actors import require_human
from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.track import Track
from ..models.user import User
from ..models.workspace import Workspace
from ..rbac.enforcer import get_user_roles
from ..services import phases as svc
from ..core.issue_lock import lock_issue, lock_workspace_tracks

ws_tracks_router = APIRouter()
repo_track_router = APIRouter()
issue_phases_router = APIRouter()


# ── schemas ────────────────────────────────────────────────────────────────────

class TrackIn(BaseModel):
    key: str = Field(..., min_length=1, max_length=40)
    label: str = Field(..., min_length=1, max_length=80)
    phases: Optional[List[dict]] = None      # omitted → implement → review (or, extending, the parent's)
    is_default: bool = False
    sort: Optional[int] = None
    parent_track_id: Optional[uuid.UUID] = Field(None, description="The track this one extends (one level)")


class TrackPatch(BaseModel):
    label: Optional[str] = Field(None, min_length=1, max_length=80)
    is_default: Optional[bool] = None
    sort: Optional[int] = None
    parent_track_id: Optional[uuid.UUID] = Field(None, description="Extend this track; null = stop extending. "
                                                                    "Either way the track's phases stay as they are.")


class PhasesIn(BaseModel):
    phases: List[dict]
    expected_updated_at: Optional[datetime] = Field(
        None, description="The track's updated_at the editor was showing. If the track has changed since, the "
                          "save is refused with a 409 (code track_changed) instead of overwriting the other "
                          "person's phases. Optional: leave it out and the save goes through as before.")


class IssuePhasesIn(BaseModel):
    phases: Optional[List[dict]] = Field(None, description="null = go back to the track's phases")


class TrackRefIn(BaseModel):
    track_id: Optional[uuid.UUID] = Field(None, description="null = follow the default")


# ── helpers ────────────────────────────────────────────────────────────────────

def _ws(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _is_manager(ws: Workspace, user: User) -> bool:
    return ws.owner_id == user.id or "admin" in (get_user_roles(user.username, ws.slug) or [])


def _member_ws(slug: str, db: Session, user: User) -> Workspace:
    ws = _ws(slug, db)
    if (ws.owner_id == user.id or getattr(user, "agent_workspace_id", None) == ws.id
            or get_user_roles(user.username, ws.slug)):
        return ws
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")


def _manager_ws(slug: str, db: Session, user: User) -> Workspace:
    require_human(user, "Only a person can change tracks")
    ws = _ws(slug, db)
    if not _is_manager(ws, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner or an admin can change tracks")
    return ws


def _track(ws: Workspace, track_id: uuid.UUID, db: Session) -> Track:
    t = db.get(Track, track_id)
    if t is None or t.workspace_id != ws.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Track not found")
    return t


def _tracks_payload(db: Session, ws: Workspace) -> dict:
    from ..models.repository import Repository
    repos = (db.query(Repository).filter(Repository.workspace_id == ws.id).order_by(Repository.name).all())
    return {"tracks": [svc.track_dict(t) for t in svc.list_tracks(db, ws.id)],
            # The workspace's projects and the track each follows (null = the workspace default).
            "projects": [{"id": str(r.id), "owner": r.owner.username if r.owner else None, "name": r.name,
                          "default_track_id": str(r.default_track_id) if r.default_track_id else None}
                         for r in repos],
            "builtin_phases": svc.BUILTIN_PHASES,
            # Rounds (step 3): after this many rounds a failed check waits for a person (0 = never ask).
            "round_check_in_after": 3 if ws.round_check_in_after is None else ws.round_check_in_after,
            "suggestions": {"artifact": list(svc.ARTIFACT_KINDS), "check": list(svc.CHECK_KINDS),
                            "owner_kinds": list(svc.OWNER_KINDS)}}


# ── workspace tracks ───────────────────────────────────────────────────────────

@ws_tracks_router.get("")
async def list_tracks(slug: str, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    """The workspace's tracks with their phases, plus the built-in fallback and suggested kinds."""
    return _tracks_payload(db, _member_ws(slug, db, current_user))


class RoundSettingsIn(BaseModel):
    round_check_in_after: int = Field(..., ge=0, le=20, description="0 = never ask")


@ws_tracks_router.patch("/settings")
async def update_round_settings(slug: str, data: RoundSettingsIn, db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user)):
    """How far agents loop on their own: after this many rounds a failed check waits for the accountable
    person before the next round (workspace managers, people only)."""
    ws = _manager_ws(slug, db, current_user)
    ws.round_check_in_after = data.round_check_in_after
    db.commit()
    return _tracks_payload(db, ws)


@ws_tracks_router.post("", status_code=201)
async def create_track(slug: str, data: TrackIn, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)) -> Any:
    ws = _manager_ws(slug, db, current_user)
    await lock_workspace_tracks(db, ws)   # one change at a time to this workspace's tracks
    parent = _track(ws, data.parent_track_id, db) if data.parent_track_id else None
    t = svc.create_track(db, ws.id, key=data.key, label=data.label, phases=data.phases,
                         is_default=data.is_default, sort=data.sort, parent=parent)
    db.commit()
    return svc.track_dict(t)


@ws_tracks_router.patch("/{track_id}")
async def update_track(slug: str, track_id: uuid.UUID, data: TrackPatch, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)) -> Any:
    ws = _manager_ws(slug, db, current_user)
    await lock_workspace_tracks(db, ws)   # one change at a time to this workspace's tracks
    t = svc.update_track(db, _track(ws, track_id, db), label=data.label, is_default=data.is_default, sort=data.sort)
    if "parent_track_id" in data.model_fields_set:
        svc.set_parent(db, t, _track(ws, data.parent_track_id, db) if data.parent_track_id else None)
    db.commit()
    return svc.track_dict(t)


@ws_tracks_router.put("/{track_id}/phases")
async def set_track_phases(slug: str, track_id: uuid.UUID, data: PhasesIn, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user)) -> Any:
    """Replace the track's phase list. Rounds already open keep the phases they started with (step 2).

    With ``expected_updated_at`` the save only goes through if the track is still the version the editor was
    showing; otherwise 409 ``track_changed`` carries the current track so the page can offer to reload it."""
    ws = _manager_ws(slug, db, current_user)
    await lock_workspace_tracks(db, ws)   # one change at a time to this workspace's tracks
    t = _track(ws, track_id, db)          # read under the lock, so it is the latest committed version
    if data.expected_updated_at is not None and not svc.same_stamp(t.updated_at, data.expected_updated_at):
        return JSONResponse(status_code=status.HTTP_409_CONFLICT,
                            content={"detail": svc.TRACK_CHANGED, "code": "track_changed", "track": svc.track_dict(t)})
    t = svc.set_track_phases(db, t, data.phases)
    db.commit()
    return svc.track_dict(t)


@ws_tracks_router.delete("/{track_id}", status_code=204)
async def delete_track(slug: str, track_id: uuid.UUID, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    """Delete a track. Projects and issues on it fall back to their defaults; tracks that extended it keep
    their phases as their own."""
    ws = _manager_ws(slug, db, current_user)
    await lock_workspace_tracks(db, ws)   # one change at a time to this workspace's tracks
    svc.delete_track(db, _track(ws, track_id, db))
    db.commit()


# ── project default track ──────────────────────────────────────────────────────

def _repo(owner: str, repo: str, db: Session, user: User):
    from .issues import get_repository_or_404
    return get_repository_or_404(owner, repo, db, user)


def _repo_track_payload(db: Session, repository) -> dict:
    t = db.get(Track, repository.default_track_id) if repository.default_track_id else None
    ws_default = svc.default_track(db, repository.workspace_id)
    return {"default_track": svc.track_ref(t), "workspace_default": svc.track_ref(ws_default),
            "tracks": [svc.track_ref(x) for x in svc.list_tracks(db, repository.workspace_id)]
            if repository.workspace_id else []}


@repo_track_router.get("/track")
async def get_repo_track(owner: str, repo: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    """The project's default track (null = the workspace default) and the tracks to pick from."""
    return _repo_track_payload(db, _repo(owner, repo, db, current_user))


@repo_track_router.put("/default-track")
async def set_repo_default_track(owner: str, repo: str, data: TrackRefIn, db: Session = Depends(get_db),
                                 current_user: User = Depends(get_current_user)) -> Any:
    """Set the track this project's issues follow. The project owner or a workspace owner / admin."""
    repository = _repo(owner, repo, db, current_user)
    ws = db.get(Workspace, repository.workspace_id) if repository.workspace_id else None
    if repository.owner_id != current_user.id and not (ws is not None and _is_manager(ws, current_user)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the project owner or a workspace owner or admin can change its track")
    svc.set_repo_default_track(db, repository, current_user, data.track_id)
    return _repo_track_payload(db, repository)


# ── an issue's phases ──────────────────────────────────────────────────────────

def _issue(owner: str, repo: str, number: int, db: Session, user: User):
    from .issues import _get_issue_or_404
    return _get_issue_or_404(owner, repo, number, db, user)


@issue_phases_router.get("/{number}/phases")
async def get_issue_phases(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user_or_api_key)) -> Any:
    """The phases in effect for this issue, where they come from (issue / track / repo / workspace /
    builtin) and the tracks it could move to."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    out = svc.view(db, issue, repository)
    out["issue_track_id"] = str(issue.track_id) if issue.track_id else None
    out["tracks"] = ([svc.track_ref(t) for t in svc.list_tracks(db, repository.workspace_id)]
                     if repository.workspace_id else [])
    return out


@issue_phases_router.put("/{number}/track")
async def set_issue_track(owner: str, repo: str, number: int, data: TrackRefIn, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)) -> Any:
    """Move the issue to a track (people only); null = follow the project's default again."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    svc.set_issue_track(db, issue, repository, current_user, data.track_id)
    return await get_issue_phases(owner, repo, number, db, current_user)


@issue_phases_router.put("/{number}/phases")
async def set_issue_phases(owner: str, repo: str, number: int, data: IssuePhasesIn,
                           db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> Any:
    """Customise this issue's phases (people only); null = back to the track's phases."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    svc.set_issue_phases(db, issue, repository, current_user, data.phases)
    return await get_issue_phases(owner, repo, number, db, current_user)
