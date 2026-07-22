"""Agent-roles API — the governed capability catalog behind agent role assignment.

Workspace-scoped: reads are open (agents can discover roles); create/update/delete are human +
workspace-owner only (accountability), like the agents catalog. Built-in roles live in code and
are customizable-not-deletable; editing one materializes a workspace override row. The freeform
``custom`` role is reserved and cannot be created/deleted.

Capabilities are ros MCP tool allow-lists only — human-only actions (close / approve / waive /
release) are never valid capabilities and enforcement stays in the ros MCP gates regardless.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.agent_role import AgentRole, BUILTIN_ROLES, CUSTOM_ROLE_KEY
from ..services import agent_role_registry
from ..schemas.agent_role import AgentRoleResponse, AgentRoleCreate, AgentRoleUpdate
# Reuse the small guards from the agents router (same accountability rules).
from .agents import _require_human, _ws_or_404, _require_owner, _slugify

agent_roles_ws_router = APIRouter()


def _resp(r: agent_role_registry.ResolvedRole) -> AgentRoleResponse:
    return AgentRoleResponse(
        key=r.key, label=r.label, description=r.description,
        capabilities=list(r.capabilities), is_builtin=r.is_builtin, pipeline=r.pipeline,
    )


@agent_roles_ws_router.get("", response_model=list[AgentRoleResponse])
async def list_roles(slug: str, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user_or_api_key)):
    """The role catalog: built-ins merged with the workspace's overrides/custom roles."""
    ws = _ws_or_404(slug, db)
    return [_resp(r) for r in agent_role_registry.list_roles(db, ws)]


@agent_roles_ws_router.post("", response_model=AgentRoleResponse, status_code=status.HTTP_201_CREATED)
async def create_role(slug: str, body: AgentRoleCreate, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    """Create a custom role. Human + owner only. Built-in / reserved keys are refused."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    key = _slugify(body.key or body.label)
    if key in BUILTIN_ROLES:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"'{key}' is a built-in role; use PATCH to customize it")
    if db.query(AgentRole).filter(AgentRole.workspace_id == ws.id, AgentRole.key == key).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"A role with key '{key}' already exists")
    row = AgentRole(
        workspace_id=ws.id, key=key, label=body.label, description=body.description or "",
        capabilities=list(body.capabilities or []), is_builtin=False, created_by_id=current_user.id,
    )
    db.add(row); db.commit()
    return _resp(agent_role_registry.get_role(db, ws, key))


@agent_roles_ws_router.patch("/{key}", response_model=AgentRoleResponse)
async def update_role(slug: str, key: str, body: AgentRoleUpdate, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    """Update a role's label / description / capabilities. Editing a built-in for the first time
    materializes a workspace override from its code defaults. Human + owner only."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)

    row = db.query(AgentRole).filter(AgentRole.workspace_id == ws.id, AgentRole.key == key).first()
    if row is None:
        if key not in BUILTIN_ROLES:
            raise HTTPException(status_code=404, detail="Role not found")
        b = BUILTIN_ROLES[key]
        row = AgentRole(
            workspace_id=ws.id, key=key, label=b["label"], description=b.get("description", ""),
            capabilities=list(b.get("capabilities", [])), is_builtin=True, created_by_id=current_user.id,
        )
        db.add(row)

    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    db.commit()
    return _resp(agent_role_registry.get_role(db, ws, key))


@agent_roles_ws_router.delete("/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(slug: str, key: str, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    """Delete a custom role. Built-ins and the reserved 'custom' role are refused. Human + owner
    only. Agents still pointing at a deleted role fall back to their own tool_policy."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    if key in BUILTIN_ROLES or key == CUSTOM_ROLE_KEY:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"'{key}' is a built-in role and cannot be deleted (PATCH to customize)")
    row = db.query(AgentRole).filter(AgentRole.workspace_id == ws.id, AgentRole.key == key).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Role not found")
    db.delete(row); db.commit()
    return
