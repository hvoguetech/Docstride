"""Workspace team members API — manage roles via Casbin.

Team roles are admin / user / customer (see rbac/enforcer.py for the permission
sets). owner and agent are structural roles and are not assignable through this
API. Only the workspace owner or an admin may mutate membership.
"""

import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from typing import List, Optional
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.security import generate_api_key, hash_api_key, api_key_hint, set_user_api_key
from ..core.access import FULL_ACCESS_ROLES, ensure_repo_access
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.api_key import ApiKey
from ..models.workspace import Workspace
from ..models.repository import Repository, RepositoryMember
from ..rbac.enforcer import (
    assign_role,
    remove_role,
    get_user_roles,
    get_workspace_members,
    check_permission,
    can_manage_members,
)

router = APIRouter()

# Roles assignable to team members. owner/agent are structural and excluded.
VALID_ROLES = ["admin", "user", "customer"]
DEFAULT_ROLE = "user"


class AddMemberRequest(BaseModel):
    # Identify the existing user to add by EITHER username or email. `username` also accepts an
    # email typed into it (the UI has one "username or email" box), so old callers keep working.
    username: Optional[str] = None
    email: Optional[str] = None
    role: str = DEFAULT_ROLE


class UpdateRoleRequest(BaseModel):
    role: str


class MemberResponse(BaseModel):
    username: str
    role: str
    email: Optional[str] = None
    user_type: Optional[str] = None


def get_workspace_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(404, "Workspace not found")
    return ws


def _require_member_admin(ws: Workspace, current_user: User):
    """Only the workspace owner or an admin may manage team membership."""
    if ws.owner_id == current_user.id:
        return
    if can_manage_members(current_user.username, ws.slug):
        return
    raise HTTPException(403, "Only the workspace owner or an admin can manage members")


def _validate_role(role: str):
    if role not in VALID_ROLES:
        raise HTTPException(400, f"Invalid role. Must be one of: {VALID_ROLES}")


def _enrich(slug: str, username: str, role: str, db: Session) -> dict:
    user = db.query(User).filter(User.username == username).first()
    return {
        "username": username,
        "role": role,
        "email": getattr(user, "email", None),
        "user_type": getattr(user, "user_type", None),
    }


@router.get("", response_model=List[MemberResponse])
async def list_members(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all members of a workspace and their team roles."""
    get_workspace_or_404(slug, db)
    return [_enrich(slug, m["username"], m["role"], db) for m in get_workspace_members(slug)]


def _resolve_member_user(db: Session, *, username: Optional[str], email: Optional[str]):
    """Find the existing user to add — by email (case-insensitive exact) or username. A value
    typed into the username box that looks like an email is treated as an email, so the single
    'username or email' field resolves either way. Returns (User|None, the identifier we searched)."""
    ident_email = (email or "").strip()
    uname = (username or "").strip()
    if not ident_email and "@" in uname:   # email typed into the username box
        ident_email, uname = uname, ""
    if ident_email:
        user = db.query(User).filter(func.lower(User.email) == ident_email.lower()).first()
        return user, ident_email
    if uname:
        return db.query(User).filter(User.username == uname).first(), uname
    return None, ""


@router.post("", response_model=MemberResponse)
async def add_member(
    slug: str,
    data: AddMemberRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add an existing user to a workspace with a team role (owner/admin only). The user may be
    identified by username OR email — inviting someone who has no account yet is a separate flow."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    _validate_role(data.role)

    if not (data.username or data.email):
        raise HTTPException(400, "Provide a username or email")

    user, ident = _resolve_member_user(db, username=data.username, email=data.email)
    if not user:
        raise HTTPException(
            404,
            f"No account found for '{ident}'. They must already have an account to be added — "
            "double-check the email/username.",
        )

    uname = user.username  # resolve to the canonical username for role assignment
    # A member holds at most one team role — clear any existing ones first so
    # re-adding doesn't stack roles.
    for old_role in get_user_roles(uname, slug):
        remove_role(uname, old_role, slug)
    assign_role(uname, data.role, slug)
    return _enrich(slug, uname, data.role, db)


@router.patch("/{username}", response_model=MemberResponse)
async def update_member_role(
    slug: str,
    username: str,
    data: UpdateRoleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a member's team role (owner/admin only)."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    _validate_role(data.role)

    for old_role in get_user_roles(username, slug):
        remove_role(username, old_role, slug)
    assign_role(username, data.role, slug)
    return _enrich(slug, username, data.role, db)


@router.delete("/{username}")
async def remove_member(
    slug: str,
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove a member from a workspace (owner/admin only)."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)

    # Guard: don't let the workspace owner be stripped of access via this API.
    owner = db.query(User).filter(User.id == ws.owner_id).first()
    if owner and owner.username == username:
        raise HTTPException(400, "Cannot remove the workspace owner")

    for role in get_user_roles(username, slug):
        remove_role(username, role, slug)

    return {"status": "removed"}


# ── Agent users ─────────────────────────────────────────────────────────────
# A dedicated agent identity (user_type='agent') scoped to a workspace. Created by
# the owner/admin, it carries its own gpc_ API key (used as X-API-Key / bearer by
# the telemetry hooks and MCP server) and holds the structural 'agent' role so its
# runs are visible in the tenant-scoped Fleet view. Agent users have no password.


class CreateAgentRequest(BaseModel):
    name: str
    model: Optional[str] = None


class AgentCreatedResponse(BaseModel):
    username: str
    email: str
    role: str
    user_type: str
    display_name: Optional[str] = None
    model: Optional[str] = None
    # Full secret — returned ONCE at creation/rotation. Only a masked hint after.
    api_key: str
    hint: str


def _agent_username(name: str, db: Session) -> str:
    """A unique, <=20-char username derived from the display name.

    ``username`` is String(20); we slug the name to <=11 chars and append a short
    random suffix, retrying on the (unlikely) collision to keep it unique.
    """
    base = re.sub(r"[^a-z0-9]+", "-", (name or "agent").lower()).strip("-")[:11] or "agent"
    for _ in range(10):
        candidate = f"{base}-{secrets.token_hex(4)}"[:20]
        if not db.query(User).filter(User.username == candidate).first():
            return candidate
    raise HTTPException(500, "Could not allocate a unique agent username")


@router.post("/agents", response_model=AgentCreatedResponse)
async def create_agent(
    slug: str,
    data: CreateAgentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a dedicated agent user in this workspace and mint its API key.

    Owner/admin only. Returns the full API key ONCE — the UI must prompt the caller
    to copy it, since only a masked hint is available afterwards.
    """
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)

    name = (data.name or "").strip()
    if not name:
        raise HTTPException(400, "Agent name is required")

    username = _agent_username(name, db)
    key = generate_api_key()
    agent = User(
        username=username,
        email=f"{username}@agent.local",
        password_hash=None,
        user_type="agent",
        agent_config={"display_name": name, **({"model": data.model} if data.model else {})},
        api_key=hash_api_key(key),
        api_key_hint=api_key_hint(key),
        created_by_id=current_user.id,  # the creator — the agent's authority ceiling (atlas #392)
    )
    db.add(agent)
    db.commit()

    # Structural 'agent' role → full-access in this workspace, so its runs surface
    # in the owner/admin's Fleet view (see fleet._accessible_repo_ids).
    assign_role(username, "agent", slug)

    # Record the agent→creator edge in FGA so an agent's authority can be ceilinged to its
    # creating user (atlas #392). Best-effort; no-op while FGA is off.
    try:
        from ..rbac import fga
        fga.set_agent_owner(username, current_user.username)
    except Exception:
        pass

    return AgentCreatedResponse(
        username=username,
        email=agent.email,
        role="agent",
        user_type="agent",
        display_name=name,
        model=data.model,
        api_key=key,
        hint=api_key_hint(key),
    )


def _workspace_agent_or_404(ws: Workspace, username: str, db: Session) -> User:
    """The agent user ``username``, provided it holds the agent role in ``ws``."""
    agent = db.query(User).filter(User.username == username).first()
    if not agent or agent.user_type != "agent":
        raise HTTPException(404, f"Agent '{username}' not found")
    if "agent" not in get_user_roles(username, ws.slug):
        raise HTTPException(404, f"Agent '{username}' is not a member of this workspace")
    return agent


@router.post("/agents/{username}/rotate-key", response_model=AgentCreatedResponse)
async def rotate_agent_key(
    slug: str,
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rotate an agent user's API key (owner/admin only). Old key stops working.

    Returns the new key ONCE. Only agent users that are members of this workspace
    can be rotated here.
    """
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    agent = _workspace_agent_or_404(ws, username, db)

    key = generate_api_key()
    set_user_api_key(agent, key)
    db.commit()

    cfg = agent.agent_config or {}
    return AgentCreatedResponse(
        username=username,
        email=agent.email,
        role="agent",
        user_type="agent",
        display_name=cfg.get("display_name"),
        model=cfg.get("model"),
        api_key=key,
        hint=api_key_hint(key),
    )


# ── Scoped agent keys ─────────────────────────────────────────────────────────
# Extra keys for an agent beyond its default one (see models/api_key.py): each can be limited to
# one project of this workspace and given an expiry, so a single agent can be handed a key per
# project/task and have it lapse or be revoked independently.


class CreateAgentKeyRequest(BaseModel):
    name: str
    # "owner/name" of a project in this workspace; omit for a workspace-wide key.
    project: Optional[str] = None
    # Days until the key stops working; null for no expiry.
    expires_in_days: Optional[int] = Field(default=90, ge=1, le=365)


class AgentKeyResponse(BaseModel):
    id: str
    name: str
    hint: str
    project: Optional[str] = None
    expires_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    created_at: Optional[datetime] = None


class AgentKeyCreatedResponse(AgentKeyResponse):
    # Full secret — returned ONCE. Only the hint afterwards.
    api_key: str


def _project_label(db: Session, repository_id) -> Optional[str]:
    if repository_id is None:
        return None
    row = (
        db.query(User.username, Repository.name)
        .join(Repository, Repository.owner_id == User.id)
        .filter(Repository.id == repository_id)
        .first()
    )
    return f"{row[0]}/{row[1]}" if row else None


def _agent_key_response(db: Session, row: ApiKey) -> dict:
    return dict(
        id=str(row.id),
        name=row.name,
        hint=row.key_hint,
        project=_project_label(db, row.repository_id),
        expires_at=row.expires_at,
        last_used_at=row.last_used_at,
        revoked_at=row.revoked_at,
        created_at=row.created_at,
    )


@router.post("/agents/{username}/keys", response_model=AgentKeyCreatedResponse)
async def create_agent_key(
    slug: str,
    username: str,
    data: CreateAgentKeyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mint an additional API key for an agent, optionally scoped to one project and time-boxed.

    Owner/admin only, and the caller must themselves be able to open the project they scope to.
    Returns the full key ONCE."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    agent = _workspace_agent_or_404(ws, username, db)

    name = (data.name or "").strip()
    if not name:
        raise HTTPException(400, "Key name is required")

    repository_id = None
    if data.project:
        owner, _, repo_name = data.project.partition("/")
        repository = (
            db.query(Repository)
            .join(User, Repository.owner_id == User.id)
            .filter(User.username == owner, Repository.name == repo_name)
            .first()
        )
        if repository is None or repository.workspace_id != ws.id:
            raise HTTPException(404, f"Project '{data.project}' not found in this workspace")
        ensure_repo_access(repository, current_user, db)
        repository_id = repository.id

    key = generate_api_key()
    row = ApiKey(
        user_id=agent.id,
        name=name[:100],
        key_hash=hash_api_key(key),
        key_hint=api_key_hint(key),
        repository_id=repository_id,
        expires_at=(datetime.now(timezone.utc) + timedelta(days=data.expires_in_days)
                    if data.expires_in_days else None),
        created_by_id=current_user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return AgentKeyCreatedResponse(**_agent_key_response(db, row), api_key=key)


@router.get("/agents/{username}/keys", response_model=List[AgentKeyResponse])
async def list_agent_keys(
    slug: str,
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """An agent's additional keys (hints only, never the secret), newest first."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    agent = _workspace_agent_or_404(ws, username, db)
    rows = (
        db.query(ApiKey)
        .filter(ApiKey.user_id == agent.id)
        .order_by(ApiKey.created_at.desc())
        .all()
    )
    return [AgentKeyResponse(**_agent_key_response(db, r)) for r in rows]


@router.delete("/agents/{username}/keys/{key_id}", response_model=AgentKeyResponse)
async def revoke_agent_key(
    slug: str,
    username: str,
    key_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Revoke one of an agent's additional keys. It stops working immediately; the row is kept."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    agent = _workspace_agent_or_404(ws, username, db)
    row = db.query(ApiKey).filter(ApiKey.id == key_id, ApiKey.user_id == agent.id).first()
    if row is None:
        raise HTTPException(404, "Key not found")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        db.commit()
    return AgentKeyResponse(**_agent_key_response(db, row))


class MemberProjectResponse(BaseModel):
    repository_id: str
    name: str
    owner: Optional[str] = None
    assigned: bool


class AssignProjectRequest(BaseModel):
    repository_id: str


def _get_user_or_404(username: str, db: Session) -> User:
    user = db.query(User).filter(User.username == username).first()
    if not user:
        raise HTTPException(404, f"User '{username}' not found")
    return user


@router.get("/{username}/projects", response_model=List[MemberProjectResponse])
async def list_member_projects(
    slug: str,
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List the workspace's projects and whether this member can access each.

    A member is considered to have access if they own the project, hold a
    full-access role (owner/admin/agent), or have an explicit grant.
    """
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    user = _get_user_or_404(username, db)

    roles = get_user_roles(username, slug) or []
    full_access = any(r in FULL_ACCESS_ROLES for r in roles)

    granted = {
        rm.repository_id
        for rm in db.query(RepositoryMember.repository_id)
        .filter(RepositoryMember.user_id == user.id)
        .all()
    }

    repos = (
        db.query(Repository, User.username)
        .join(User, Repository.owner_id == User.id)
        .filter(Repository.workspace_id == ws.id)
        .all()
    )
    return [
        MemberProjectResponse(
            repository_id=str(r.id),
            name=r.name,
            owner=owner,
            assigned=full_access or r.owner_id == user.id or r.id in granted,
        )
        for (r, owner) in repos
    ]


@router.post("/{username}/projects")
async def assign_member_project(
    slug: str,
    username: str,
    data: AssignProjectRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Grant a member access to a specific project (owner/admin only)."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    user = _get_user_or_404(username, db)

    repo = (
        db.query(Repository)
        .filter(Repository.id == data.repository_id, Repository.workspace_id == ws.id)
        .first()
    )
    if not repo:
        raise HTTPException(404, "Project not found in this workspace")

    exists = (
        db.query(RepositoryMember)
        .filter(
            RepositoryMember.repository_id == repo.id,
            RepositoryMember.user_id == user.id,
        )
        .first()
    )
    if not exists:
        db.add(
            RepositoryMember(
                repository_id=repo.id,
                user_id=user.id,
                granted_by=current_user.id,
            )
        )
        db.commit()
        try:  # mirror the per-project grant into FGA (no-op while off)
            from ..rbac import fga
            fga.grant_repo_member(user.username, repo.id)
        except Exception:
            pass
    return {"status": "assigned", "repository_id": str(repo.id), "username": username}


@router.delete("/{username}/projects/{repository_id}")
async def unassign_member_project(
    slug: str,
    username: str,
    repository_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Revoke a member's access to a specific project (owner/admin only)."""
    ws = get_workspace_or_404(slug, db)
    _require_member_admin(ws, current_user)
    user = _get_user_or_404(username, db)

    db.query(RepositoryMember).filter(
        RepositoryMember.repository_id == repository_id,
        RepositoryMember.user_id == user.id,
    ).delete()
    db.commit()
    try:  # mirror the revoke into FGA (no-op while off)
        from ..rbac import fga
        fga.revoke_repo_member(user.username, repository_id)
    except Exception:
        pass
    return {"status": "unassigned", "repository_id": repository_id, "username": username}


@router.get("/{username}/permissions")
async def get_member_permissions(
    slug: str,
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Check what permissions a user has in this workspace."""
    get_workspace_or_404(slug, db)

    roles = get_user_roles(username, slug)

    resources = [
        "issues", "documents", "sections", "groups", "releases",
        "milestones", "labels", "projects", "automations", "gates",
        "folders", "comments", "workspace", "members",
    ]
    actions = ["read", "create", "update", "delete", "review", "comment"]

    permissions = {}
    for resource in resources:
        permissions[resource] = {
            action: check_permission(username, slug, resource, action)
            for action in actions
        }

    return {"username": username, "roles": roles, "permissions": permissions}
