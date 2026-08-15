"""External-pipeline commands + crew transport (docs/external-pipelines-plan.md, pull-loop slice).

Two routers:
  * ``commands_ws_router`` (/workspaces/{slug}/commands) — owner-only: register a command bound to a
    minted scoped agent, list commands, and invoke one (enqueue a CommandInvocation).
  * ``agent_transport_router`` (/agent) — the customer-hosted crew authenticates with its scoped
    ``gpc_`` key and PULLs work (GET /work), claims it, then returns an outcome (POST /outcomes),
    which lands as a governed proposal pending human ratification. Push delivery + event triggers are
    a later increment; this is the pull path (safe behind a firewall).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.crypto import encrypt_secret
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace
from ..models.command import (
    Command, CommandInvocation, CommandTrigger, CommandBinding, OVERRIDABLE_CAPABILITIES,
)
from ..models.repository import Repository
from ..models.proposal import Proposal, PROPOSAL_KINDS
from ..services import agent_authz, command_dispatch, capability_contract

commands_ws_router = APIRouter()       # /workspaces/{slug}/commands  (owner-managed)
agent_transport_router = APIRouter()   # /agent                        (scoped-key crew transport)


# ── helpers ──────────────────────────────────────────────────────────────────

def _ws_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _require_owner(ws: Workspace, user: User) -> None:
    if ws.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner can manage commands")


def _bound_agent_or_404(db: Session, username: str, ws: Workspace) -> User:
    agent = db.query(User).filter(User.username == username, User.user_type == "agent").first()
    if agent is None or str(agent.agent_workspace_id) != str(ws.id) or not agent.agent_definition_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="No scoped agent with that username in this workspace (mint one first)")
    return agent


# ── schemas ──────────────────────────────────────────────────────────────────

class CommandCreate(BaseModel):
    slug: str
    title: str
    description: Optional[str] = None
    # A minted scoped agent (Agents → Mint key). Required for PULL (the crew authenticates with the
    # key); optional for PUSH (a signed webhook needs no agent identity).
    agent_username: Optional[str] = None
    input_schema: Optional[dict] = None
    delivery_mode: str = "pull"    # 'pull' (crew polls) or 'push' (signed webhook on invoke)
    endpoint_url: Optional[str] = None      # required for push
    signing_secret: Optional[str] = None    # push HMAC secret (stored encrypted)


class CommandResponse(BaseModel):
    id: str
    slug: str
    title: str
    description: Optional[str]
    agent_username: Optional[str]
    enabled: bool
    delivery_mode: str


class TriggerCreate(BaseModel):
    event_key: str
    filter: Optional[dict] = None


class TriggerResponse(BaseModel):
    id: str
    event_key: str
    filter: Optional[dict]
    enabled: bool


class BindingCreate(BaseModel):
    capability: str                          # a built-in capability, e.g. 'refine'
    command_slug: str                        # a command in THIS workspace to dispatch to
    repository_id: Optional[str] = None      # repo-scoped override; omit for a workspace-default
    enabled: bool = True


class BindingResponse(BaseModel):
    id: str
    capability: str
    command_slug: str
    repository_id: Optional[str]
    enabled: bool


class InvokeRequest(BaseModel):
    payload: Optional[dict] = None


class InvocationResponse(BaseModel):
    id: str
    correlation_token: str
    command_slug: str
    status: str
    payload: Optional[dict] = None


class OutcomeRequest(BaseModel):
    correlation_token: str
    kind: str                      # one of PROPOSAL_KINDS
    payload: Optional[dict] = None
    rationale: Optional[str] = None


# ── workspace-scoped registration + invoke (owner only) ──────────────────────

@commands_ws_router.post("", response_model=CommandResponse, status_code=status.HTTP_201_CREATED)
async def create_command(slug: str, body: CommandCreate, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Register a command bound to a minted scoped agent (human + owner only)."""
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    cmd_slug = (body.slug or "").strip().lower()
    if not cmd_slug:
        raise HTTPException(status_code=422, detail="slug is required")
    if db.query(Command).filter(Command.workspace_id == ws.id, Command.slug == cmd_slug).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A command with this slug already exists")
    mode = (body.delivery_mode or "pull").lower()
    if mode not in ("pull", "push"):
        raise HTTPException(status_code=422, detail="delivery_mode must be 'pull' or 'push'")
    if mode == "push" and not body.endpoint_url:
        raise HTTPException(status_code=422, detail="endpoint_url is required for push delivery")
    # Push = a signed webhook to your endpoint → no minted agent needed. Pull = the crew polls with a
    # scoped key → it must name one. So the agent is optional for push, required for pull.
    agent = _bound_agent_or_404(db, body.agent_username, ws) if body.agent_username else None
    if agent is None and mode == "pull":
        raise HTTPException(status_code=422,
                            detail="agent_username is required for pull delivery (the crew authenticates with its scoped key)")
    cmd = Command(
        workspace_id=ws.id, slug=cmd_slug, title=body.title or cmd_slug,
        description=body.description, agent_user_id=(agent.id if agent else None), input_schema=body.input_schema,
        delivery_mode=mode, endpoint_url=body.endpoint_url if mode == "push" else None,
        signing_secret_enc=encrypt_secret(body.signing_secret) if (mode == "push" and body.signing_secret) else None,
        created_by_id=current_user.id,
    )
    db.add(cmd); db.commit(); db.refresh(cmd)
    return CommandResponse(id=str(cmd.id), slug=cmd.slug, title=cmd.title, description=cmd.description,
                           agent_username=(agent.username if agent else None), enabled=cmd.enabled,
                           delivery_mode=cmd.delivery_mode)


@commands_ws_router.get("", response_model=list[CommandResponse])
async def list_commands(slug: str, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    rows = db.query(Command).filter(Command.workspace_id == ws.id).order_by(Command.slug).all()
    unames = {u.id: u.username for u in db.query(User).filter(
        User.id.in_([c.agent_user_id for c in rows if c.agent_user_id])).all()}
    return [CommandResponse(id=str(c.id), slug=c.slug, title=c.title, description=c.description,
                            agent_username=unames.get(c.agent_user_id), enabled=c.enabled,
                            delivery_mode=c.delivery_mode) for c in rows]


@commands_ws_router.post("/{cmd_slug}/invoke", response_model=InvocationResponse,
                         status_code=status.HTTP_201_CREATED)
async def invoke_command(slug: str, cmd_slug: str, body: InvokeRequest, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Invoke a command → enqueue an invocation the bound crew will pull. Owner-only for now."""
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    cmd = db.query(Command).filter(Command.workspace_id == ws.id, Command.slug == cmd_slug).first()
    if cmd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Command not found")
    if not cmd.enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Command is disabled")
    inv = command_dispatch.create_invocation(db, cmd, body.payload, invoked_by_id=current_user.id)
    return InvocationResponse(id=str(inv.id), correlation_token=inv.correlation_token,
                              command_slug=cmd.slug, status=inv.status, payload=inv.payload)


# ── event triggers (owner only) ──────────────────────────────────────────────

@commands_ws_router.post("/{cmd_slug}/triggers", response_model=TriggerResponse,
                         status_code=status.HTTP_201_CREATED)
async def create_trigger(slug: str, cmd_slug: str, body: TriggerCreate, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Bind an event to a command → it auto-invokes when that event fires in this workspace."""
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    cmd = db.query(Command).filter(Command.workspace_id == ws.id, Command.slug == cmd_slug).first()
    if cmd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Command not found")
    if body.event_key not in command_dispatch.TRIGGERABLE_EVENTS:
        raise HTTPException(status_code=422,
                            detail=f"unknown event; one of {command_dispatch.TRIGGERABLE_EVENTS}")
    tr = CommandTrigger(command_id=cmd.id, workspace_id=ws.id, event_key=body.event_key,
                        filter=body.filter, created_by_id=current_user.id)
    db.add(tr); db.commit(); db.refresh(tr)
    return TriggerResponse(id=str(tr.id), event_key=tr.event_key, filter=tr.filter, enabled=tr.enabled)


@commands_ws_router.get("/{cmd_slug}/triggers", response_model=list[TriggerResponse])
async def list_triggers(slug: str, cmd_slug: str, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    cmd = db.query(Command).filter(Command.workspace_id == ws.id, Command.slug == cmd_slug).first()
    if cmd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Command not found")
    rows = db.query(CommandTrigger).filter(CommandTrigger.command_id == cmd.id).all()
    return [TriggerResponse(id=str(t.id), event_key=t.event_key, filter=t.filter, enabled=t.enabled) for t in rows]


@commands_ws_router.delete("/triggers/{trigger_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_trigger(slug: str, trigger_id: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    tr = db.query(CommandTrigger).filter(CommandTrigger.id == trigger_id,
                                         CommandTrigger.workspace_id == ws.id).first()
    if tr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trigger not found")
    db.delete(tr); db.commit()


# ── capability overrides: bind a built-in capability to a command (owner only) ──
# docs/command-overrides-increment-1.md

@commands_ws_router.get("/capabilities")
async def list_capabilities(slug: str, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    """The overridable capabilities + their published output contracts (what an external workflow
    must return). Owner-only, since it's a workspace-configuration surface."""
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    return {"overridable": list(OVERRIDABLE_CAPABILITIES), **capability_contract.describe()}


@commands_ws_router.post("/bindings", response_model=BindingResponse,
                         status_code=status.HTTP_201_CREATED)
async def upsert_binding(slug: str, body: BindingCreate, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Bind a capability to a command (upsert per scope). A repo-scoped binding overrides the
    workspace-default. The command must be push-mode to back a synchronous capability like /refine —
    we validate that here so the binding can't silently fail at dispatch time."""
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    cap = (body.capability or "").strip().lower()
    if cap not in OVERRIDABLE_CAPABILITIES:
        raise HTTPException(status_code=422,
                            detail=f"unknown capability; one of {list(OVERRIDABLE_CAPABILITIES)}")
    cmd = db.query(Command).filter(Command.workspace_id == ws.id,
                                   Command.slug == (body.command_slug or "").strip().lower()).first()
    if cmd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Command not found")
    # Increment 1 backs synchronous capabilities with push-mode commands only (async is the follow-up).
    if cmd.delivery_mode != "push" or not cmd.endpoint_url:
        raise HTTPException(status_code=422, detail=(
            "command must be push-mode with an endpoint_url to back a synchronous capability "
            "(pull-mode async override is not yet available)"))

    repo_id = (body.repository_id or "").strip() or None
    if repo_id is not None:
        repo = db.query(Repository).filter(Repository.id == repo_id,
                                           Repository.workspace_id == ws.id).first()
        if repo is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="Repository not found in this workspace")

    q = db.query(CommandBinding).filter(CommandBinding.workspace_id == ws.id,
                                        CommandBinding.capability == cap)
    q = q.filter(CommandBinding.repository_id == repo_id) if repo_id else \
        q.filter(CommandBinding.repository_id.is_(None))
    binding = q.first()
    if binding is None:
        binding = CommandBinding(workspace_id=ws.id, repository_id=repo_id, capability=cap,
                                 command_id=cmd.id, enabled=body.enabled, created_by_id=current_user.id)
        db.add(binding)
    else:
        binding.command_id = cmd.id
        binding.enabled = body.enabled
    db.commit(); db.refresh(binding)
    return BindingResponse(id=str(binding.id), capability=binding.capability, command_slug=cmd.slug,
                           repository_id=str(binding.repository_id) if binding.repository_id else None,
                           enabled=binding.enabled)


@commands_ws_router.get("/bindings", response_model=list[BindingResponse])
async def list_bindings(slug: str, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    rows = db.query(CommandBinding).filter(CommandBinding.workspace_id == ws.id).all()
    slugs = {c.id: c.slug for c in db.query(Command).filter(
        Command.id.in_([b.command_id for b in rows])).all()} if rows else {}
    return [BindingResponse(id=str(b.id), capability=b.capability,
                            command_slug=slugs.get(b.command_id, "?"),
                            repository_id=str(b.repository_id) if b.repository_id else None,
                            enabled=b.enabled) for b in rows]


@commands_ws_router.delete("/bindings/{binding_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_binding(slug: str, binding_id: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    binding = db.query(CommandBinding).filter(CommandBinding.id == binding_id,
                                              CommandBinding.workspace_id == ws.id).first()
    if binding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Binding not found")
    db.delete(binding); db.commit()


# ── crew transport (scoped-key auth: the calling principal IS the bound agent) ──

def _require_calling_agent(current_user: User) -> None:
    if not agent_authz.is_bound_agent(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="This endpoint is for a scoped agent key")


@agent_transport_router.get("/work", response_model=list[InvocationResponse])
async def pull_work(limit: int = 20, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user_or_api_key)):
    """Pending invocations for the calling scoped agent, oldest first (long-poll/claim loop)."""
    _require_calling_agent(current_user)
    rows = (db.query(CommandInvocation)
            .filter(CommandInvocation.agent_user_id == current_user.id,
                    CommandInvocation.status == "pending")
            .order_by(CommandInvocation.created_at.asc()).limit(min(limit, 100)).all())
    slugs = {c.id: c.slug for c in db.query(Command).filter(
        Command.id.in_([r.command_id for r in rows])).all()} if rows else {}
    return [InvocationResponse(id=str(r.id), correlation_token=r.correlation_token,
                               command_slug=slugs.get(r.command_id, ""), status=r.status,
                               payload=r.payload) for r in rows]


@agent_transport_router.post("/work/{invocation_id}/claim", response_model=InvocationResponse)
async def claim_work(invocation_id: str, db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_user_or_api_key)):
    _require_calling_agent(current_user)
    inv = db.query(CommandInvocation).filter(CommandInvocation.id == invocation_id).first()
    if inv is None or str(inv.agent_user_id) != str(current_user.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invocation not found")
    if inv.status != "pending":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Invocation is {inv.status}")
    inv.status = "claimed"
    inv.claimed_at = datetime.now(timezone.utc)
    db.commit()
    cmd = db.query(Command).filter(Command.id == inv.command_id).first()
    return InvocationResponse(id=str(inv.id), correlation_token=inv.correlation_token,
                              command_slug=cmd.slug if cmd else "", status=inv.status, payload=inv.payload)


class OutcomeResponse(BaseModel):
    invocation_id: str
    proposal_id: str
    status: str


@agent_transport_router.post("/outcomes", response_model=OutcomeResponse,
                             status_code=status.HTTP_201_CREATED)
async def submit_outcome(body: OutcomeRequest, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user_or_api_key)):
    """Return a crew's outcome → a governed proposal pending human ratification. Idempotent per
    invocation: a done invocation returns its existing proposal."""
    _require_calling_agent(current_user)
    if body.kind not in PROPOSAL_KINDS:
        raise HTTPException(status_code=422, detail=f"invalid kind; one of {list(PROPOSAL_KINDS)}")
    inv = (db.query(CommandInvocation)
           .filter(CommandInvocation.correlation_token == body.correlation_token).first())
    if inv is None or str(inv.agent_user_id) != str(current_user.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invocation not found")
    if inv.status == "done" and inv.proposal_id:
        return OutcomeResponse(invocation_id=str(inv.id), proposal_id=str(inv.proposal_id), status="pending")

    prop = Proposal(
        workspace_id=inv.workspace_id, kind=body.kind, payload=body.payload,
        rationale=body.rationale, status="pending", proposed_by=current_user.id,
    )
    db.add(prop); db.flush()
    inv.status = "done"
    inv.outcome = {"kind": body.kind, "payload": body.payload}
    inv.proposal_id = prop.id
    inv.completed_at = datetime.now(timezone.utc)
    db.commit()
    return OutcomeResponse(invocation_id=str(inv.id), proposal_id=str(prop.id), status="pending")
