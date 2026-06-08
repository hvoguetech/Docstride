"""Workspace members API — manage roles via Casbin."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import List
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..rbac.enforcer import assign_role, remove_role, get_user_roles, get_workspace_members, check_permission

router = APIRouter()

VALID_ROLES = ["owner", "admin", "member", "viewer", "agent"]


class AddMemberRequest(BaseModel):
    username: str
    role: str = "member"


class UpdateRoleRequest(BaseModel):
    role: str


class MemberResponse(BaseModel):
    username: str
    role: str


def get_workspace_or_404(slug: str, db: Session):
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(404, "Workspace not found")
    return ws


@router.get("", response_model=List[MemberResponse])
async def list_members(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all members of a workspace."""
    get_workspace_or_404(slug, db)
    return get_workspace_members(slug)


@router.post("", response_model=MemberResponse)
async def add_member(
    slug: str,
    data: AddMemberRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add a member to a workspace with a role."""
    get_workspace_or_404(slug, db)

    user = db.query(User).filter(User.username == data.username).first()
    if not user:
        raise HTTPException(404, f"User '{data.username}' not found")

    if data.role not in VALID_ROLES:
        raise HTTPException(400, f"Invalid role. Must be one of: {VALID_ROLES}")

    assign_role(data.username, data.role, slug)
    return {"username": data.username, "role": data.role}


@router.patch("/{username}", response_model=MemberResponse)
async def update_member_role(
    slug: str,
    username: str,
    data: UpdateRoleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a member's role."""
    get_workspace_or_404(slug, db)

    if data.role not in VALID_ROLES:
        raise HTTPException(400, f"Invalid role. Must be one of: {VALID_ROLES}")

    for old_role in get_user_roles(username, slug):
        remove_role(username, old_role, slug)

    assign_role(username, data.role, slug)
    return {"username": username, "role": data.role}


@router.delete("/{username}")
async def remove_member(
    slug: str,
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove a member from a workspace."""
    get_workspace_or_404(slug, db)

    for role in get_user_roles(username, slug):
        remove_role(username, role, slug)

    return {"status": "removed"}


@router.get("/{username}/permissions")
async def get_member_permissions(
    slug: str,
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Check what permissions a user has."""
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