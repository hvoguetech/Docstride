"""Workspace Teams API — named member groups (atlas #404).

A Team is a workspace-scoped set of people you grant access to as a unit (the FGA `group`
grantee). Distinct from issue Groups. Membership changes dual-write
`group:<team_id>#member@user:<username>` into OpenFGA (best-effort; no-op while
RBAC_FGA_ENABLED is off). Mutations are workspace owner/admin only.
"""

import re
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..models.team import Team, TeamMember
from ..rbac.enforcer import get_user_roles
from ..rbac import fga
from .members import get_workspace_or_404, _require_member_admin, _resolve_member_user

router = APIRouter()


class TeamCreate(BaseModel):
    name: str
    description: Optional[str] = None
    icon: Optional[str] = None
    color: Optional[str] = None
    granted_role: Optional[str] = None   # admin/user/customer — members inherit it for project access


class TeamUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    icon: Optional[str] = None           # send explicit null to clear
    color: Optional[str] = None
    granted_role: Optional[str] = None   # send explicit null to clear; omit to leave unchanged


# Roles a team may confer (structural owner/agent are never team-granted).
_GRANTABLE_ROLES = {"admin", "user", "customer"}


def _valid_granted_role(role: Optional[str]) -> Optional[str]:
    """Normalise a team's granted role: blank/None → None (no grant); else must be grantable."""
    if role is None:
        return None
    role = role.strip()
    if not role:
        return None
    if role not in _GRANTABLE_ROLES:
        raise HTTPException(400, f"Role must be one of {sorted(_GRANTABLE_ROLES)} (or empty to clear)")
    return role


_KEY_RE = re.compile(r"^[a-z0-9-]{1,32}$")


def _valid_key(value: Optional[str], what: str, max_len: int) -> Optional[str]:
    """An icon / colour key: blank → None; else lowercase letters, digits and hyphens."""
    if value is None:
        return None
    value = value.strip().lower()
    if not value:
        return None
    if len(value) > max_len or not _KEY_RE.match(value):
        raise HTTPException(400, f"Invalid team {what}")
    return value


class AddTeamMemberRequest(BaseModel):
    username: Optional[str] = None
    email: Optional[str] = None


class TeamMemberOut(BaseModel):
    user_id: str
    username: str
    email: Optional[str] = None
    user_type: Optional[str] = None


class TeamResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    icon: Optional[str] = None
    color: Optional[str] = None
    granted_role: Optional[str] = None
    member_count: int
    members: List[TeamMemberOut] = []


def _require_ws_access(ws: Workspace, current_user: User) -> None:
    """Any workspace member (owner or role-holder) may read teams."""
    if ws.owner_id == current_user.id:
        return
    if not get_user_roles(current_user.username, ws.slug):
        raise HTTPException(403, "Access denied")


def _serialize(db: Session, team: Team) -> TeamResponse:
    rows = (
        db.query(TeamMember, User)
        .join(User, User.id == TeamMember.user_id)
        .filter(TeamMember.team_id == team.id)
        .all()
    )
    members = [
        TeamMemberOut(user_id=str(u.id), username=u.username, email=u.email, user_type=u.user_type)
        for _, u in rows
    ]
    return TeamResponse(
        id=str(team.id), name=team.name, description=team.description,
        icon=team.icon, color=team.color,
        granted_role=team.granted_role,
        member_count=len(members), members=members,
    )


def _team_or_404(db: Session, ws: Workspace, team_id: str) -> Team:
    team = db.query(Team).filter(Team.id == team_id, Team.workspace_id == ws.id).first()
    if not team:
        raise HTTPException(404, "Team not found")
    return team


@router.get("", response_model=List[TeamResponse])
async def list_teams(
    slug: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    _require_ws_access(ws, current_user)
    teams = db.query(Team).filter(Team.workspace_id == ws.id).order_by(Team.name).all()
    return [_serialize(db, t) for t in teams]


@router.post("", response_model=TeamResponse, status_code=201)
async def create_team(
    slug: str, data: TeamCreate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(400, "Team name is required")
    if db.query(Team).filter(Team.workspace_id == ws.id, Team.name == name).first():
        raise HTTPException(409, "A team with this name already exists in this workspace")
    team = Team(workspace_id=ws.id, name=name, description=data.description,
                icon=_valid_key(data.icon, "icon", 32), color=_valid_key(data.color, "colour", 16),
                granted_role=_valid_granted_role(data.granted_role), created_by=current_user.id)
    db.add(team)
    db.commit()
    db.refresh(team)
    return _serialize(db, team)


@router.get("/{team_id}", response_model=TeamResponse)
async def get_team(
    slug: str, team_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    _require_ws_access(ws, current_user)
    return _serialize(db, _team_or_404(db, ws, team_id))


@router.patch("/{team_id}", response_model=TeamResponse)
async def update_team(
    slug: str, team_id: str, data: TeamUpdate,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    team = _team_or_404(db, ws, team_id)
    if data.name is not None:
        name = data.name.strip()
        if not name:
            raise HTTPException(400, "Team name cannot be empty")
        clash = (
            db.query(Team)
            .filter(Team.workspace_id == ws.id, Team.name == name, Team.id != team.id)
            .first()
        )
        if clash:
            raise HTTPException(409, "A team with this name already exists in this workspace")
        team.name = name
    if data.description is not None:
        team.description = data.description
    if "icon" in data.model_fields_set:
        team.icon = _valid_key(data.icon, "icon", 32)
    if "color" in data.model_fields_set:
        team.color = _valid_key(data.color, "colour", 16)
    # Explicit in the payload (even null) → set/clear the conferred role; omitted → leave unchanged.
    if "granted_role" in data.model_fields_set:
        team.granted_role = _valid_granted_role(data.granted_role)
    db.commit()
    db.refresh(team)
    return _serialize(db, team)


@router.delete("/{team_id}", status_code=204)
async def delete_team(
    slug: str, team_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    team = _team_or_404(db, ws, team_id)
    # Best-effort: drop each member's FGA group tuple before removing the team.
    member_usernames = [
        u.username
        for _, u in db.query(TeamMember, User)
        .join(User, User.id == TeamMember.user_id)
        .filter(TeamMember.team_id == team.id).all()
    ]
    db.delete(team)
    db.commit()
    for uname in member_usernames:
        try:
            fga.revoke_group_member(team_id, uname)
        except Exception:
            pass


@router.post("/{team_id}/members", response_model=TeamResponse, status_code=201)
async def add_team_member(
    slug: str, team_id: str, data: AddTeamMemberRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    team = _team_or_404(db, ws, team_id)
    user, ident = _resolve_member_user(db, username=data.username, email=data.email)
    if not user:
        raise HTTPException(404, f"No account found for '{ident}'")
    exists = (
        db.query(TeamMember)
        .filter(TeamMember.team_id == team.id, TeamMember.user_id == user.id).first()
    )
    if not exists:
        db.add(TeamMember(team_id=team.id, user_id=user.id))
        db.commit()
        try:  # mirror into FGA (no-op while off)
            fga.grant_group_member(team.id, user.username)
        except Exception:
            pass
    return _serialize(db, team)


@router.delete("/{team_id}/members/{user_id}", response_model=TeamResponse)
async def remove_team_member(
    slug: str, team_id: str, user_id: str,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
):
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    team = _team_or_404(db, ws, team_id)
    user = db.query(User).filter(User.id == user_id).first()
    db.query(TeamMember).filter(
        TeamMember.team_id == team.id, TeamMember.user_id == user_id
    ).delete()
    db.commit()
    if user:
        try:
            fga.revoke_group_member(team.id, user.username)
        except Exception:
            pass
    return _serialize(db, team)
