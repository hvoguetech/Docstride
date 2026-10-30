"""Agents control-plane API (spec 6162984c, M1).

Workspace-scoped catalog + human-gated CRUD over the Agent Registry, plus a repo-scoped
effective-config read. Reads are open to anyone with access (agents included — they can
discover their own effective config); create/update/delete are **human + workspace-owner
only** (accountability), exactly like skills create + prompt publish.

This is a *configuration* surface only — it cannot grant a bypass. Whatever tool_policy an
agent carries, every write at run time still goes through the ros MCP's human-gated tools,
so no binding can let an agent approve, advance readiness, mark an AC met, waive, or ship.
"""

from __future__ import annotations

import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace
from ..models.repository import Repository
from ..models.agent_definition import AgentDefinition, BUILTIN_AGENTS, NODE_TYPES, AGENT_RUNTIMES
from ..services import agent_registry
from ..schemas.agent_definition import (
    AgentResponse, AgentCreate, AgentUpdate, EffectiveConfigResponse,
)
from ..core.actors import acts_as_agent

agents_ws_router = APIRouter()     # catalog + manage, workspace-scoped
agents_repo_router = APIRouter()   # effective config, repo-scoped


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return s or "agent"


def _require_human(u: User) -> None:
    if acts_as_agent(u):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Accountability action: only a human can manage agents")


def _ws_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _require_owner(ws: Workspace, u: User) -> None:
    if ws.owner_id != u.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner can manage agents")


def _repo_or_404(owner: str, repo: str, db: Session, u: User) -> Repository:
    repository = (
        db.query(Repository).join(User, Repository.owner_id == User.id)
        .filter(User.username == owner, Repository.name == repo).first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")
    ensure_repo_access(repository, u, db)
    return repository


def _validate_enums(*, node_type=None, runtime=None) -> None:
    if node_type is not None and node_type not in NODE_TYPES:
        raise HTTPException(status_code=422, detail=f"invalid node_type; one of {list(NODE_TYPES)}")
    if runtime is not None and runtime not in AGENT_RUNTIMES:
        raise HTTPException(status_code=422, detail=f"invalid runtime; one of {list(AGENT_RUNTIMES)}")


# ── workspace-scoped catalog + management ───────────────────────────────────────

@agents_ws_router.get("", response_model=list[AgentResponse])
async def list_agents(slug: str, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user_or_api_key)):
    """The workspace's agent catalog: the built-ins merged with any workspace overrides/custom
    agents (a row with a built-in's key overrides that built-in)."""
    ws = _ws_or_404(slug, db)
    return [AgentResponse.model_validate(a) for a in agent_registry.list_agents(db, ws)]


@agents_ws_router.get("/{key}", response_model=AgentResponse)
async def get_agent(slug: str, key: str, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user_or_api_key)):
    ws = _ws_or_404(slug, db)
    agent = agent_registry.get_agent(db, ws, key)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return AgentResponse.model_validate(agent)


@agents_ws_router.post("", response_model=AgentResponse, status_code=status.HTTP_201_CREATED)
async def create_agent(slug: str, body: AgentCreate, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    """Create a custom (non-built-in) agent. Human + owner only. Built-in keys are reserved —
    customize a built-in with PATCH instead."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    _validate_enums(node_type=body.node_type, runtime=body.runtime)
    key = _slugify(body.key or body.display_name)
    if key in BUILTIN_AGENTS:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"'{key}' is a built-in agent; use PATCH to customize it")
    if db.query(AgentDefinition).filter(AgentDefinition.workspace_id == ws.id,
                                        AgentDefinition.key == key).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"An agent with key '{key}' already exists")
    row = AgentDefinition(
        workspace_id=ws.id, key=key, display_name=body.display_name,
        description=body.description or "", node_type=body.node_type, role_key=body.role_key,
        prompt_key=body.prompt_key,
        skill_slugs=body.skill_slugs, model=body.model, tool_policy=body.tool_policy,
        enabled=body.enabled, runtime=body.runtime, is_builtin=False,
        created_by_id=current_user.id,
    )
    db.add(row); db.commit()
    return AgentResponse.model_validate(agent_registry.get_agent(db, ws, key))


@agents_ws_router.patch("/{key}", response_model=AgentResponse)
async def update_agent(slug: str, key: str, body: AgentUpdate, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    """Update an agent's binding. Customizing a built-in for the first time materializes an
    override row from its code defaults, then applies the patch. Human + owner only."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    _validate_enums(node_type=body.node_type, runtime=body.runtime)

    row = (db.query(AgentDefinition)
           .filter(AgentDefinition.workspace_id == ws.id, AgentDefinition.key == key).first())
    if row is None:
        if key not in BUILTIN_AGENTS:
            raise HTTPException(status_code=404, detail="Agent not found")
        # First edit of a built-in → seed an override row from its code defaults.
        b = BUILTIN_AGENTS[key]
        row = AgentDefinition(
            workspace_id=ws.id, key=key, display_name=b["display_name"],
            description=b["description"], node_type=b["node_type"], role_key=b["node_type"],
            prompt_key=b.get("prompt_key"),
            skill_slugs=[], model=None, tool_policy=list(b.get("tool_policy", [])),
            enabled=True, runtime=b.get("runtime", "spec_agent"), is_builtin=True,
            created_by_id=current_user.id,
        )
        db.add(row)

    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    db.commit()
    return AgentResponse.model_validate(agent_registry.get_agent(db, ws, key))


@agents_ws_router.delete("/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent(slug: str, key: str, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    """Delete a custom agent. Built-ins are refused (they can be customized via PATCH, never
    removed). Human + owner only."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    if key in BUILTIN_AGENTS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"'{key}' is a built-in agent and cannot be deleted (PATCH to customize)")
    row = (db.query(AgentDefinition)
           .filter(AgentDefinition.workspace_id == ws.id, AgentDefinition.key == key).first())
    if row is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    db.delete(row); db.commit()
    return


# ── scoped-key minting (bind an agent key to this definition → enforcement) ──────

class MintKeyRequest(BaseModel):
    label: Optional[str] = None          # display name for the minted agent (defaults to the definition)
    repository: Optional[str] = None     # "owner/repo" to confine the key to ONE repo; else workspace-wide
    repository_id: Optional[str] = None  # same, by id (UI convenience); takes precedence
    # Key lifetime in days (agent-readiness M3.1); omitted = no expiry. Rotate before it lapses.
    expires_in_days: Optional[int] = Field(None, ge=1, le=730)


class MintedKeyResponse(BaseModel):
    username: str
    api_key: str
    hint: Optional[str]
    definition_key: str
    workspace: str
    repository: Optional[str]
    allowed_tools: list[str]
    expires_at: Optional[str] = None


@agents_ws_router.post("/{key}/mint-key", response_model=MintedKeyResponse,
                       status_code=status.HTTP_201_CREATED)
async def mint_agent_key(slug: str, key: str, body: Optional[MintKeyRequest] = None,
                         db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Mint a SCOPED agent key bound to this AgentDefinition + workspace (human + owner only).

    The returned ``gpc_`` key authenticates an external agent/crew as an agent-user whose ros-tool
    calls are confined to this definition's effective allow-list and this workspace
    (services/agent_authz). This is how enforcement is activated for a real caller — vs. today's
    full-access agent keys. Shown ONCE; the minted principal is a normal workspace agent member, so
    rotate/revoke it afterwards on the Team → agents surface."""
    from .members import _agent_username
    from ..core.security import generate_api_key, hash_api_key, api_key_hint
    from ..rbac.enforcer import assign_role

    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)

    cfg = agent_registry.get_effective_config(db, ws, None, key)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"Agent '{key}' not found in this workspace")

    # Optional repo confinement: a repository in THIS workspace, by id (precedence) or "owner/repo".
    repo_id = None
    repo_full = None
    repository = None
    if body and body.repository_id:
        repository = db.query(Repository).filter(Repository.id == body.repository_id).first()
    elif body and body.repository:
        parts = body.repository.split("/", 1)
        if len(parts) != 2:
            raise HTTPException(status_code=422, detail="repository must be 'owner/repo'")
        r_owner, r_name = parts
        repository = (db.query(Repository).join(User, Repository.owner_id == User.id)
                      .filter(User.username == r_owner, Repository.name == r_name).first())
    if body and (body.repository_id or body.repository):
        if repository is None or str(repository.workspace_id) != str(ws.id):
            raise HTTPException(status_code=404, detail="Repository not found in this workspace")
        repo_id = repository.id
        r_owner_row = db.query(User.username).filter(User.id == repository.owner_id).first()
        repo_full = f"{r_owner_row[0]}/{repository.name}" if r_owner_row else repository.name

    label = (body.label if body else None) or getattr(cfg, "display_name", None) or key
    username = _agent_username(label, db)
    api_key = generate_api_key()
    agent = User(
        username=username,
        email=f"{username}@agent.local",
        password_hash=None,
        user_type="agent",
        agent_config={"display_name": label, "definition_key": key},
        api_key=hash_api_key(api_key),
        api_key_hint=api_key_hint(api_key),
        created_by_id=current_user.id,          # authority ceiling (atlas #392)
        agent_definition_key=key,               # ← scopes the key (enforcement binding)
        agent_workspace_id=ws.id,
        agent_repository_id=repo_id,            # ← optional repo confinement
        api_key_expires_at=_expiry(body.expires_in_days if body else None),
    )
    db.add(agent)
    db.commit()

    # Structural 'agent' role → workspace access; enforcement confines WHICH tools it may call.
    assign_role(username, "agent", slug)
    try:  # agent→creator FGA edge (best-effort; no-op while off)
        from ..rbac import fga
        fga.set_agent_owner(username, current_user.username)
    except Exception:
        pass

    return MintedKeyResponse(
        username=username, api_key=api_key, hint=api_key_hint(api_key),
        definition_key=key, workspace=slug, repository=repo_full,
        allowed_tools=sorted(cfg.tool_policy or []),
        expires_at=agent.api_key_expires_at.isoformat() if agent.api_key_expires_at else None,
    )


def _expiry(days: Optional[int]):
    from datetime import datetime, timedelta, timezone
    return datetime.now(timezone.utc) + timedelta(days=days) if days else None


# ── repo-scoped effective config (what the runtime consumes / the UI previews) ──

@agents_repo_router.get("/{key}/effective", response_model=EffectiveConfigResponse)
async def get_effective(owner: str, repo: str, key: str, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user_or_api_key)):
    """The resolved effective config for this agent at a repo scope: prompt (repo → workspace →
    platform → code override chain), materialized skills, resolved model, and tool policy."""
    repository = _repo_or_404(owner, repo, db, current_user)
    ws = None
    if repository.workspace_id:
        ws = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
    eff = agent_registry.get_effective_config(db, ws, repository, key)
    if eff is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    return EffectiveConfigResponse.model_validate(eff)
