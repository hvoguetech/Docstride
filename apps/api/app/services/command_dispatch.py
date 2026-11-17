"""Dispatch for external-pipeline commands (docs/external-pipelines-plan.md).

Shared invoke path used by both manual invoke and event triggers: create a ``CommandInvocation`` the
crew will pull, and — when the command is push-configured — POST a signed envelope to its endpoint.
``on_event`` is registered on the event bus so a bound event auto-invokes its command(s).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import threading
from datetime import datetime, timezone
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import SessionLocal
from ..core.crypto import decrypt_secret
from ..models.command import Command, CommandInvocation, CommandTrigger
from ..models.repository import Repository
from .event_bus import event_bus

logger = logging.getLogger(__name__)

# Events a command trigger may bind to (mirrors the event_bus.emit sites).
TRIGGERABLE_EVENTS = [
    "issue_created", "issue_closed", "issue_state_changed", "issue_status_changed", "issue_labeled", "issue_assigned",
    "comment_added", "review_requested", "signoff_requested",
    "document_revised", "document_locked", "document_unlocked",
    "release_shipped", "milestone_closed",
    # rounds + hand-offs (docs/agent-loop-plan.md, step 2): filter e.g. {"to_role": "builder"}
    "round_opened", "handoff_created", "handoff_claimed", "check_recorded", "artifact_ready",
]


class DispatchError(RuntimeError):
    """A synchronous command dispatch failed (unreachable, non-2xx, or non-JSON response)."""


def create_invocation(db: Session, command: Command, payload: Optional[dict],
                      invoked_by_id=None, schedule_push: bool = True) -> CommandInvocation:
    """Enqueue an invocation for ``command`` and, if push-configured, deliver it (best-effort).

    ``schedule_push=False`` skips the fire-and-forget webhook — used by ``dispatch_sync``, which
    delivers and awaits the response itself."""
    inv = CommandInvocation(
        command_id=command.id, workspace_id=command.workspace_id, agent_user_id=command.agent_user_id,
        correlation_token=secrets.token_urlsafe(24), status="pending",
        payload=payload, invoked_by_id=invoked_by_id,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    if schedule_push and command.delivery_mode == "push" and command.endpoint_url:
        _schedule_push(command.endpoint_url, decrypt_secret(command.signing_secret_enc),
                       _envelope(command, inv))
    return inv


def _fail_invocation(db: Session, inv: CommandInvocation, msg: str) -> None:
    inv.status = "failed"
    inv.error = (msg or "")[:2000]
    inv.completed_at = datetime.now(timezone.utc)
    db.commit()


def dispatch_sync(db: Session, command: Command, payload: Optional[dict], *,
                  timeout: float = 120.0) -> dict:
    """Synchronously dispatch to a push-mode command and return its parsed JSON outcome.

    POSTs an HMAC-signed envelope to ``endpoint_url`` and AWAITS the response body (the capability
    contract JSON), recording the outcome on the invocation. Push-mode only — a pull-mode command
    cannot back a synchronous capability yet (async claim/outcome is the follow-up). Raises
    ``DispatchError`` on any transport failure; the caller maps it to a clear HTTP error and does
    NOT fall back to the built-in flow. (docs/command-overrides-increment-1.md)"""
    if command.delivery_mode != "push" or not command.endpoint_url:
        raise DispatchError(
            f"command '{command.slug}' must be push-mode with an endpoint_url to back a synchronous "
            "capability (pull-mode async override is not yet enabled)")

    inv = create_invocation(db, command, payload, schedule_push=False)
    body = json.dumps(_envelope(command, inv)).encode()
    headers = {"Content-Type": "application/json", "X-Correlation-Token": inv.correlation_token}
    sig = sign(decrypt_secret(command.signing_secret_enc), body)
    if sig:
        headers["X-Signature"] = sig

    try:
        resp = httpx.post(command.endpoint_url, content=body, headers=headers, timeout=timeout)
    except httpx.HTTPError as e:
        _fail_invocation(db, inv, f"delivery failed: {e}")
        raise DispatchError(f"could not reach the external workflow: {e}")

    if resp.status_code // 100 != 2:
        snippet = (resp.text or "")[:300]
        _fail_invocation(db, inv, f"HTTP {resp.status_code}: {snippet}")
        raise DispatchError(f"external workflow returned HTTP {resp.status_code}: {snippet}")

    try:
        data = resp.json()
    except ValueError as e:
        _fail_invocation(db, inv, f"invalid JSON: {e}")
        raise DispatchError(f"external workflow did not return valid JSON: {e}")

    # Accept either the contract object directly or an {"outcome": {...}} wrapper.
    outcome = (data.get("outcome")
               if isinstance(data, dict) and isinstance(data.get("outcome"), dict) else data)
    inv.status = "done"
    inv.outcome = data if isinstance(data, dict) else {"value": data}
    inv.completed_at = datetime.now(timezone.utc)
    db.commit()
    return outcome


def run_command(db: Session, command: Command, payload: Optional[dict], *, actor_id=None) -> dict:
    """Execute a command's action synchronously and return a result dict — the member-facing path
    (Builder slash-menu / standalone run). Raises ``DispatchError`` on any failure.

    - webhook → POST the signed envelope, await the response (``dispatch_sync``).
    - prompt  → run ``prompt_template`` through the workspace's configured LLM → ``{"result": text}``.
    - queue   → enqueue an invocation for a crew to PULL → ``{"status": "queued", ...}``.
    """
    action = command.action_type or ("webhook" if command.delivery_mode == "push" else "queue")
    if action == "webhook":
        return dispatch_sync(db, command, payload)
    if action == "queue":
        inv = create_invocation(db, command, payload, invoked_by_id=actor_id)
        return {"status": "queued", "invocation_id": str(inv.id),
                "correlation_token": inv.correlation_token}
    if action == "prompt":
        return _run_prompt(db, command, payload, actor_id=actor_id)
    raise DispatchError(f"command '{command.slug}' has an unknown action_type '{action}'")


def _run_prompt(db: Session, command: Command, payload: Optional[dict], *, actor_id=None) -> dict:
    """action_type='prompt' — run the command's template through the workspace's configured LLM.
    The template is the system prompt; the user message is payload['input'] (the text a Builder user
    typed after the slash command) or the JSON payload. Records the outcome on an invocation."""
    from ..models.workspace import Workspace          # local imports avoid an import-time cycle
    from . import ai_stage_resolver
    from .llm import call_llm

    if not (command.prompt_template or "").strip():
        raise DispatchError(f"command '{command.slug}' has no prompt template configured")
    creds = ai_stage_resolver.effective_creds(db, command.workspace_id, "spec_writer")
    if not creds.api_key:
        raise DispatchError("the workspace's AI stage is not configured — set a model + key to run "
                            "prompt commands")
    payload = payload or {}
    user_msg = payload.get("input")
    if not isinstance(user_msg, str) or not user_msg.strip():
        user_msg = json.dumps(payload) if payload else "(no input)"
    ws = db.query(Workspace).filter(Workspace.id == command.workspace_id).first()
    inv = create_invocation(db, command, payload, invoked_by_id=actor_id, schedule_push=False)
    text = call_llm(command.prompt_template, user_msg, model=creds.model, api_key=creds.api_key,
                    stage="spec_writer", workspace_slug=(ws.slug if ws else None))
    if not text or not text.strip():
        _fail_invocation(db, inv, "the model returned no text")
        raise DispatchError("the model returned no text")
    inv.status = "done"
    inv.outcome = {"result": text}
    inv.completed_at = datetime.now(timezone.utc)
    db.commit()
    return {"result": text, "invocation_id": str(inv.id)}


def _envelope(command: Command, inv: CommandInvocation) -> dict:
    return {
        "kind": "invoke", "command": command.slug, "correlation_token": inv.correlation_token,
        "invocation_id": str(inv.id), "workspace_id": str(command.workspace_id), "payload": inv.payload,
    }


def sign(secret: Optional[str], body: bytes) -> Optional[str]:
    """``sha256=<hmac>`` so the crew can verify a push envelope is from us. None if no secret."""
    if not secret:
        return None
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


# ── inbound signed-URL trigger ────────────────────────────────────────────────
# A command may expose a signed URL an external system POSTs/GETs to fire it. The signature binds the
# URL to ONE command via that command's own trigger secret, so the receiving endpoint can verify the
# URL is genuine (issued by us) and was assigned to this exact command — a forged or tampered URL, or
# one minted for a different command, fails verification. Optional ``exp`` (epoch seconds) time-boxes it.

def trigger_signature(secret: str, command_id: str, exp: Optional[str] = None) -> str:
    """HMAC-SHA256 hex over ``command_id`` (+ ``\\n{exp}`` when a URL carries an expiry)."""
    msg = command_id if not exp else f"{command_id}\n{exp}"
    return hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()


def verify_trigger(secret: Optional[str], command_id: str, sig: Optional[str],
                   exp: Optional[str] = None) -> bool:
    """True iff ``sig`` is a genuine signature for ``command_id`` under ``secret`` and not expired.
    Constant-time compare; any missing/tampered/expired input is a clean False."""
    if not secret or not sig:
        return False
    if exp:
        try:
            if int(exp) < int(datetime.now(timezone.utc).timestamp()):
                return False  # expired
        except (TypeError, ValueError):
            return False
    expected = trigger_signature(secret, command_id, exp)
    return hmac.compare_digest(expected, str(sig))


def trigger_path(command: Command) -> Optional[str]:
    """The stable signed inbound-trigger path for a command (relative to the API base), or None when
    no trigger secret is set. The web layer prepends the API origin to make a pasteable URL."""
    secret = decrypt_secret(command.trigger_secret_enc)
    if not secret:
        return None
    sig = trigger_signature(secret, str(command.id))
    return f"{settings.API_V1_STR}/hooks/commands/{command.id}?sig={sig}"


def _schedule_push(url: str, secret: Optional[str], envelope: dict) -> None:
    def _run():
        try:
            body = json.dumps(envelope).encode()
            headers = {"Content-Type": "application/json"}
            sig = sign(secret, body)
            if sig:
                headers["X-Signature"] = sig
            httpx.post(url, content=body, headers=headers, timeout=15.0)
        except Exception:  # pragma: no cover - delivery is best-effort
            logger.warning("command push delivery failed to %s", url, exc_info=True)
    try:
        threading.Thread(target=_run, daemon=True).start()
    except Exception:  # pragma: no cover
        logger.debug("could not schedule command push", exc_info=True)


def _resolve_workspace_id(db: Session, data: dict):
    if not isinstance(data, dict):
        return None
    if data.get("workspace_id"):
        return data["workspace_id"]
    rid = data.get("repository_id")
    if rid:
        row = db.query(Repository.workspace_id).filter(Repository.id == rid).first()
        return row[0] if row else None
    return None


def _matches(flt: Optional[dict], data: dict) -> bool:
    """Optional filter: every key in ``flt`` must equal the same top-level key in the event data."""
    if not flt:
        return True
    return all(data.get(k) == v for k, v in flt.items())


def is_self_trigger(cmd: Command, data: Optional[dict]) -> bool:
    """Loop guard (agent-readiness M4.1): an event caused by a command's own agent never re-invokes that
    command — otherwise an agent reacting to e.g. issue_status_changed would trigger itself forever."""
    actor = (data or {}).get("actor") or {}
    return bool(cmd.agent_user_id and actor.get("id") and str(actor.get("id")) == str(cmd.agent_user_id))


def run_due_schedules(db: Session, now=None) -> int:
    """Invoke every enabled command schedule that fired since it last ran (agent-readiness M4.2).
    Catches up at most one missed tick (no backlog replay). Returns invocations created."""
    from datetime import datetime, timezone
    from ..models.orchestration import CommandSchedule
    from . import cron
    now = now or datetime.now(timezone.utc)
    made = 0
    for s in db.query(CommandSchedule).filter(CommandSchedule.enabled.is_(True)).all():
        last = s.last_run_at or s.created_at
        if last is not None and last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        try:
            due = cron.due_between(s.cron, last or now, now)
        except ValueError:
            logger.warning("command schedule %s has an invalid cron %r", s.id, s.cron)
            continue
        if not due:
            continue
        cmd = db.query(Command).filter(Command.id == s.command_id, Command.enabled.is_(True)).first()
        s.last_run_at = now
        if cmd is not None:
            create_invocation(db, cmd, {"event": "schedule", "schedule_id": str(s.id), "cron": s.cron,
                                        "data": s.payload or {}}, invoked_by_id=None)
            made += 1
    db.commit()
    return made


def on_event(event_type: str, data: dict, db: Session = None) -> int:
    """event_bus handler: invoke every enabled command bound to this event in the event's workspace.
    Returns the number of invocations created. ``db`` is opened per-call by the bus; tests pass one."""
    own = db is None
    if own:
        db = SessionLocal()
    made = 0
    try:
        ws_id = _resolve_workspace_id(db, data or {})
        if ws_id is None:
            return 0
        triggers = (db.query(CommandTrigger)
                    .filter(CommandTrigger.workspace_id == ws_id,
                            CommandTrigger.event_key == event_type,
                            CommandTrigger.enabled.is_(True)).all())
        for tr in triggers:
            if not _matches(tr.filter, data or {}):
                continue
            cmd = db.query(Command).filter(Command.id == tr.command_id, Command.enabled.is_(True)).first()
            if cmd is None:
                continue
            if is_self_trigger(cmd, data):
                logger.info("command trigger skipped: %s would re-trigger its own agent on %s", cmd.slug, event_type)
                continue
            create_invocation(db, cmd, {"event": event_type, "data": data}, invoked_by_id=None)
            made += 1
    except Exception:  # pragma: no cover - a trigger must never break the emitting request
        logger.warning("command trigger dispatch failed for %s", event_type, exc_info=True)
    finally:
        if own:
            db.close()
    return made


def register() -> None:
    """Wire the trigger dispatcher onto the event bus (idempotent enough for a single import)."""
    for ev in TRIGGERABLE_EVENTS:
        event_bus.on(ev, on_event)


register()  # runs when this module is first imported (via the commands router at app startup)
