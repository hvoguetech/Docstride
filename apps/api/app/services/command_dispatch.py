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
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from ..core.database import SessionLocal
from ..core.crypto import decrypt_secret
from ..models.command import Command, CommandInvocation, CommandTrigger
from ..models.repository import Repository
from .event_bus import event_bus

logger = logging.getLogger(__name__)

# Events a command trigger may bind to (mirrors the event_bus.emit sites).
TRIGGERABLE_EVENTS = [
    "issue_created", "issue_closed", "issue_state_changed", "issue_labeled", "issue_assigned",
    "comment_added", "review_requested", "signoff_requested",
    "document_revised", "document_locked", "document_unlocked",
    "release_shipped", "milestone_closed",
]


def create_invocation(db: Session, command: Command, payload: Optional[dict],
                      invoked_by_id=None) -> CommandInvocation:
    """Enqueue an invocation for ``command`` and, if push-configured, deliver it (best-effort)."""
    inv = CommandInvocation(
        command_id=command.id, workspace_id=command.workspace_id, agent_user_id=command.agent_user_id,
        correlation_token=secrets.token_urlsafe(24), status="pending",
        payload=payload, invoked_by_id=invoked_by_id,
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    if command.delivery_mode == "push" and command.endpoint_url:
        _schedule_push(command.endpoint_url, decrypt_secret(command.signing_secret_enc),
                       _envelope(command, inv))
    return inv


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
