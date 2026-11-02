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

import secrets as _secrets
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.access import workspace_roles
from ..core.config import settings
from ..core.database import get_db
from ..core.crypto import encrypt_secret, decrypt_secret
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..middleware.rate_limit import limiter, get_rate_limit_string
from ..models.user import User
from ..models.workspace import Workspace
from ..models.command import (
    Command, CommandInvocation, CommandTrigger, CommandBinding, OVERRIDABLE_CAPABILITIES,
    ACTION_TYPES,
)
from ..models.repository import Repository
from ..models.proposal import Proposal, PROPOSAL_KINDS
from ..services import agent_authz, command_dispatch, capability_contract

commands_ws_router = APIRouter()       # /workspaces/{slug}/commands  (owner-managed)
agent_transport_router = APIRouter()   # /agent                        (scoped-key crew transport)
command_hooks_router = APIRouter()     # /hooks/commands               (public, signed-URL trigger)

# Built-in Builder composer slash commands — a custom command may not take these slugs (it would
# shadow/duplicate the built-in in the slash-menu). Keep in sync with the web composer registries.
RESERVED_COMMAND_SLUGS = frozenset({
    "spec", "ask", "refine", "invite", "preview", "search", "plan", "aireview", "review", "finalize",
})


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


def _require_member(ws: Workspace, user: User, db: Session) -> None:
    """Owner OR any user with a role in the workspace. Managing commands is owner-only, but running
    one + listing the runnable ones (the Builder slash-menu) is open to members."""
    if ws.owner_id == user.id or bool(workspace_roles(db, user, ws)):
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                        detail="You must be a member of this workspace")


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
    # ``action_type`` (webhook|prompt|queue) is the first-class discriminator. When omitted it's
    # derived from delivery_mode for back-compat (push→webhook, else queue).
    action_type: Optional[str] = None
    # webhook: POST a signed envelope to endpoint_url (signing_secret verifies it, stored encrypted).
    endpoint_url: Optional[str] = None
    signing_secret: Optional[str] = None
    # prompt: run this template through the workspace's configured LLM.
    prompt_template: Optional[str] = None
    # queue: a minted scoped agent (Agents → Mint key) whose crew PULLs the work.
    agent_username: Optional[str] = None
    input_schema: Optional[dict] = None
    show_in_builder: bool = True             # appear in the Builder chat slash-menu
    delivery_mode: Optional[str] = None      # legacy alias; action_type is preferred


class CommandUpdate(BaseModel):
    """All-optional partial update (owner-only). action_type may be switched; the resulting command
    is re-validated for the fields its action requires."""
    title: Optional[str] = None
    description: Optional[str] = None
    enabled: Optional[bool] = None
    action_type: Optional[str] = None
    endpoint_url: Optional[str] = None
    signing_secret: Optional[str] = None
    prompt_template: Optional[str] = None
    agent_username: Optional[str] = None
    input_schema: Optional[dict] = None
    show_in_builder: Optional[bool] = None


class CommandResponse(BaseModel):
    id: str
    slug: str
    title: str
    description: Optional[str]
    agent_username: Optional[str]
    enabled: bool
    delivery_mode: str
    action_type: str
    prompt_template: Optional[str] = None
    show_in_builder: bool = True
    # Inbound signed-URL trigger. ``trigger_url`` is the RELATIVE path (the web prepends the API
    # origin); None when no trigger is configured. ``has_trigger`` is a convenience flag.
    trigger_url: Optional[str] = None
    has_trigger: bool = False


def _command_response(cmd: Command, agent_username: Optional[str]) -> "CommandResponse":
    return CommandResponse(
        id=str(cmd.id), slug=cmd.slug, title=cmd.title, description=cmd.description,
        agent_username=agent_username, enabled=cmd.enabled, delivery_mode=cmd.delivery_mode,
        action_type=cmd.action_type, prompt_template=cmd.prompt_template,
        show_in_builder=bool(cmd.show_in_builder),
        trigger_url=command_dispatch.trigger_path(cmd), has_trigger=bool(cmd.trigger_secret_enc),
    )


class AvailableCommand(BaseModel):
    """A runnable command for the Builder slash-menu (member-readable; no secrets/templates)."""
    slug: str
    title: str
    description: Optional[str]
    action_type: str


class RunResponse(BaseModel):
    slug: str
    result: Optional[str] = None            # prompt / webhook text result (if any)
    status: str                             # 'done' | 'queued'
    invocation_id: Optional[str] = None
    outcome: Optional[dict] = None          # full structured outcome (webhook contract / raw)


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

def _resolve_action(db: Session, ws: Workspace, *, action, delivery_mode, endpoint_url,
                    prompt_template, agent_username):
    """Resolve + validate the action discriminator for create/update. Returns
    (action, delivery_mode, agent_or_None). action defaults from the legacy delivery_mode."""
    action = (action or "").strip().lower()
    if not action:
        action = "webhook" if (delivery_mode or "").lower() == "push" else "queue"
    if action not in ACTION_TYPES:
        raise HTTPException(status_code=422, detail=f"action_type must be one of {list(ACTION_TYPES)}")
    agent = None
    if action == "webhook":
        if not endpoint_url:
            raise HTTPException(status_code=422, detail="endpoint_url is required for a webhook command")
        delivery = "push"
    elif action == "prompt":
        if not (prompt_template or "").strip():
            raise HTTPException(status_code=422, detail="prompt_template is required for a prompt command")
        delivery = "pull"
    else:  # queue
        agent = _bound_agent_or_404(db, agent_username, ws) if agent_username else None
        if agent is None:
            raise HTTPException(status_code=422, detail="agent_username is required for a queue command "
                                "(the crew authenticates with its scoped key)")
        delivery = "pull"
    return action, delivery, agent


@commands_ws_router.post("", response_model=CommandResponse, status_code=status.HTTP_201_CREATED)
async def create_command(slug: str, body: CommandCreate, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Register a custom command (human + owner only). The action is a webhook, an AI prompt, or a
    crew queue (action_type; legacy delivery_mode still accepted)."""
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    cmd_slug = (body.slug or "").strip().lower()
    if not cmd_slug:
        raise HTTPException(status_code=422, detail="slug is required")
    if cmd_slug in RESERVED_COMMAND_SLUGS:
        raise HTTPException(status_code=422,
                            detail=f"'{cmd_slug}' is a built-in command; choose another slug")
    if db.query(Command).filter(Command.workspace_id == ws.id, Command.slug == cmd_slug).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A command with this slug already exists")
    action, delivery, agent = _resolve_action(
        db, ws, action=body.action_type, delivery_mode=body.delivery_mode,
        endpoint_url=body.endpoint_url, prompt_template=body.prompt_template,
        agent_username=body.agent_username)
    cmd = Command(
        workspace_id=ws.id, slug=cmd_slug, title=body.title or cmd_slug, description=body.description,
        action_type=action, delivery_mode=delivery, input_schema=body.input_schema,
        show_in_builder=body.show_in_builder,
        agent_user_id=(agent.id if agent else None),
        endpoint_url=body.endpoint_url if action == "webhook" else None,
        signing_secret_enc=encrypt_secret(body.signing_secret) if (action == "webhook" and body.signing_secret) else None,
        prompt_template=body.prompt_template if action == "prompt" else None,
        created_by_id=current_user.id,
    )
    db.add(cmd); db.commit(); db.refresh(cmd)
    return _command_response(cmd, agent.username if agent else None)


@commands_ws_router.patch("/{cmd_slug}", response_model=CommandResponse)
async def update_command(slug: str, cmd_slug: str, body: CommandUpdate, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Partial update of a command (owner-only). Re-validates the action's required fields."""
    ws, cmd = _cmd_by_slug_or_404(slug, cmd_slug, db, current_user)
    # Effective fields = incoming value, else the command's current value.
    eff = lambda new, cur: cur if new is None else new
    cur_agent_username = cmd.agent_user.username if cmd.agent_user else None
    action, delivery, agent = _resolve_action(
        db, ws,
        action=eff(body.action_type, cmd.action_type),
        delivery_mode=None,
        endpoint_url=eff(body.endpoint_url, cmd.endpoint_url),
        prompt_template=eff(body.prompt_template, cmd.prompt_template),
        agent_username=eff(body.agent_username, cur_agent_username))
    if body.title is not None: cmd.title = body.title
    if body.description is not None: cmd.description = body.description
    if body.enabled is not None: cmd.enabled = body.enabled
    if body.input_schema is not None: cmd.input_schema = body.input_schema
    if body.show_in_builder is not None: cmd.show_in_builder = body.show_in_builder
    cmd.action_type = action
    cmd.delivery_mode = delivery
    cmd.agent_user_id = agent.id if (action == "queue" and agent) else None
    cmd.endpoint_url = eff(body.endpoint_url, cmd.endpoint_url) if action == "webhook" else None
    if action == "webhook" and body.signing_secret is not None:
        cmd.signing_secret_enc = encrypt_secret(body.signing_secret)
    cmd.prompt_template = eff(body.prompt_template, cmd.prompt_template) if action == "prompt" else None
    db.commit(); db.refresh(cmd)
    return _command_response(cmd, cmd.agent_user.username if cmd.agent_user else None)


@commands_ws_router.get("", response_model=list[CommandResponse])
async def list_commands(slug: str, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    rows = db.query(Command).filter(Command.workspace_id == ws.id).order_by(Command.slug).all()
    unames = {u.id: u.username for u in db.query(User).filter(
        User.id.in_([c.agent_user_id for c in rows if c.agent_user_id])).all()}
    return [_command_response(c, unames.get(c.agent_user_id)) for c in rows]


@commands_ws_router.get("/available", response_model=list[AvailableCommand])
async def list_available_commands(slug: str, db: Session = Depends(get_db),
                                  current_user: User = Depends(get_current_user)):
    """The enabled, builder-visible commands a MEMBER may run — powers the Builder slash-menu.
    No secrets/templates exposed. Members (not just owners) can read this."""
    ws = _ws_or_404(slug, db)
    _require_member(ws, current_user, db)
    rows = (db.query(Command)
            .filter(Command.workspace_id == ws.id, Command.enabled.is_(True),
                    Command.show_in_builder.is_(True))
            .order_by(Command.slug).all())
    return [AvailableCommand(slug=c.slug, title=c.title, description=c.description,
                             action_type=c.action_type) for c in rows]


@commands_ws_router.post("/{cmd_slug}/run", response_model=RunResponse)
async def run_command_endpoint(slug: str, cmd_slug: str, body: InvokeRequest,
                               db: Session = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    """Run a command and return its result (member-accessible — the Builder invokes this). webhook +
    prompt run synchronously and return text; queue enqueues for a crew. Distinct from the owner-only
    /invoke (pure enqueue)."""
    ws = _ws_or_404(slug, db)
    _require_member(ws, current_user, db)
    cmd = db.query(Command).filter(Command.workspace_id == ws.id, Command.slug == cmd_slug).first()
    if cmd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Command not found")
    if not cmd.enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Command is disabled")
    try:
        out = command_dispatch.run_command(db, cmd, body.payload, actor_id=current_user.id)
    except command_dispatch.DispatchError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))
    queued = out.get("status") == "queued"
    result = out.get("result")
    if result is None and not queued and isinstance(out, dict):
        # a webhook contract with no dedicated 'result' — surface a compact text view
        result = out.get("content") or out.get("html")
    return RunResponse(slug=cmd.slug, result=result, status="queued" if queued else "done",
                       invocation_id=out.get("invocation_id"),
                       outcome=out if not queued else None)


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


def _cmd_by_slug_or_404(slug: str, cmd_slug: str, db: Session, user: User) -> tuple[Workspace, Command]:
    ws = _ws_or_404(slug, db)
    _require_owner(ws, user)
    cmd = db.query(Command).filter(Command.workspace_id == ws.id, Command.slug == cmd_slug).first()
    if cmd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Command not found")
    return ws, cmd


@commands_ws_router.post("/{cmd_slug}/trigger-url", response_model=CommandResponse,
                         status_code=status.HTTP_201_CREATED)
async def mint_trigger_url(slug: str, cmd_slug: str, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user)):
    """Mint (or ROTATE) the command's inbound signed-URL trigger. Generates a fresh per-command
    trigger secret and returns the command with its signed ``trigger_url``. Rotating invalidates any
    previously issued URL for this command (kill-switch). Owner-only."""
    ws, cmd = _cmd_by_slug_or_404(slug, cmd_slug, db, current_user)
    cmd.trigger_secret_enc = encrypt_secret(_secrets.token_urlsafe(32))
    db.commit(); db.refresh(cmd)
    uname = cmd.agent_user.username if cmd.agent_user else None
    return _command_response(cmd, uname)


@commands_ws_router.delete("/{cmd_slug}/trigger-url", response_model=CommandResponse)
async def disable_trigger_url(slug: str, cmd_slug: str, db: Session = Depends(get_db),
                              current_user: User = Depends(get_current_user)):
    """Disable the inbound trigger (clears the secret → every issued URL stops working). Owner-only."""
    ws, cmd = _cmd_by_slug_or_404(slug, cmd_slug, db, current_user)
    cmd.trigger_secret_enc = None
    db.commit(); db.refresh(cmd)
    uname = cmd.agent_user.username if cmd.agent_user else None
    return _command_response(cmd, uname)


@commands_ws_router.delete("/{command_ref}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_command(slug: str, command_ref: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """Delete a command (by id or slug). Cascades to its invocations/triggers/bindings. Owner-only."""
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    q = db.query(Command).filter(Command.workspace_id == ws.id)
    try:
        cmd = q.filter(Command.id == uuid.UUID(command_ref)).first()
    except (ValueError, TypeError):
        cmd = None
    if cmd is None:
        cmd = q.filter(Command.slug == command_ref).first()
    if cmd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Command not found")
    db.delete(cmd); db.commit()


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


# ── schedules: run a command on a cron (owner only; agent-readiness M4.2) ──────


class ScheduleCreate(BaseModel):
    cron: str                              # five fields, UTC — e.g. "0 9 * * 1-5"
    payload: Optional[dict] = None         # passed to the command as its input
    enabled: bool = True


class ScheduleResponse(BaseModel):
    id: str
    cron: str
    payload: Optional[dict]
    enabled: bool
    last_run_at: Optional[str]


def _schedule_response(s) -> "ScheduleResponse":
    return ScheduleResponse(id=str(s.id), cron=s.cron, payload=s.payload, enabled=s.enabled,
                            last_run_at=s.last_run_at.isoformat() if s.last_run_at else None)


@commands_ws_router.post("/{cmd_slug}/schedules", response_model=ScheduleResponse,
                         status_code=status.HTTP_201_CREATED)
async def create_schedule(slug: str, cmd_slug: str, body: ScheduleCreate, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    """Run this command (and its agent) on a cron schedule."""
    from ..models.orchestration import CommandSchedule
    from ..services import cron
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    cmd = db.query(Command).filter(Command.workspace_id == ws.id, Command.slug == cmd_slug).first()
    if cmd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Command not found")
    try:
        cron.parse(body.cron)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=f"Invalid cron: {e}")
    sch = CommandSchedule(command_id=cmd.id, workspace_id=ws.id, cron=body.cron.strip(), payload=body.payload,
                          enabled=body.enabled, created_by_id=current_user.id)
    db.add(sch); db.commit(); db.refresh(sch)
    return _schedule_response(sch)


@commands_ws_router.get("/{cmd_slug}/schedules", response_model=list[ScheduleResponse])
async def list_schedules(slug: str, cmd_slug: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    from ..models.orchestration import CommandSchedule
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    cmd = db.query(Command).filter(Command.workspace_id == ws.id, Command.slug == cmd_slug).first()
    if cmd is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Command not found")
    return [_schedule_response(s) for s in
            db.query(CommandSchedule).filter(CommandSchedule.command_id == cmd.id).order_by(CommandSchedule.created_at).all()]


@commands_ws_router.delete("/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(slug: str, schedule_id: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    from ..models.orchestration import CommandSchedule
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    s = db.query(CommandSchedule).filter(CommandSchedule.id == schedule_id,
                                         CommandSchedule.workspace_id == ws.id).first()
    if s is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    db.delete(s); db.commit()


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


# ── public signed-URL trigger (no session auth: the signature IS the credential) ──
# GET or POST /hooks/commands/{command_id}?sig=<hmac>[&exp=<epoch>]. The endpoint verifies the sig
# against the command's own trigger secret, so it can confirm the URL is genuine + assigned to THIS
# command before firing it. Rate-limited (unauthenticated) and returns a uniform 401 on any signature
# failure so command ids can't be enumerated.

async def _hook_payload(request: Request) -> dict:
    """POST → JSON body (dict, else wrapped); GET → query params minus the signature fields."""
    if request.method == "POST":
        try:
            body = await request.json()
        except Exception:
            return {}
        return body if isinstance(body, dict) else {"body": body}
    return {k: v for k, v in request.query_params.items() if k not in ("sig", "exp")}


@command_hooks_router.api_route("/commands/{command_id}", methods=["GET", "POST"],
                                status_code=status.HTTP_202_ACCEPTED)
@limiter.limit(get_rate_limit_string(authenticated=False))
async def trigger_command_via_url(command_id: str, request: Request, sig: str = "",
                                  exp: Optional[str] = None, db: Session = Depends(get_db)):
    """Fire a command from a genuine signed URL → enqueue an invocation (delivered exactly like a
    manual invoke). No session auth; the signature is the bearer credential."""
    invalid = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing signature")
    try:
        cid = uuid.UUID(command_id)
    except (ValueError, TypeError):
        raise invalid
    cmd = db.query(Command).filter(Command.id == cid).first()
    secret = decrypt_secret(cmd.trigger_secret_enc) if cmd else None
    # Uniform 401 for {unknown command, no trigger configured, bad/expired signature} — no enumeration.
    if cmd is None or not secret or not command_dispatch.verify_trigger(secret, command_id, sig, exp):
        raise invalid
    if not cmd.enabled:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Command is disabled")
    payload = await _hook_payload(request)
    inv = command_dispatch.create_invocation(db, cmd, payload, invoked_by_id=None)
    return {"invocation_id": str(inv.id), "correlation_token": inv.correlation_token, "status": inv.status}
