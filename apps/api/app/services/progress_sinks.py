"""Forward agent journal events to a workspace's progress sinks (agent work journal, part F).

Progress tracking is a separate product exposing an MCP server; Atlas stays the system of record and
forwards a copy. ``queue`` (called inside the request's transaction) parks events on the session;
after commit they're handed to a Celery task (off the request path), which calls each subscribed sink:

* ``kind=mcp``     — Atlas acts as an MCP client (Streamable HTTP): initialize, then ``tools/call``
  ``tool_name`` with the payload (renamed through ``arg_map``).
* ``kind=webhook`` — a JSON POST, signed with HMAC-SHA256 of the body (``X-Atlas-Signature``).

Each payload carries a stable ``id`` so the receiver can de-duplicate retries. No sinks = nothing sent.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from typing import Optional

import httpx
from sqlalchemy import event
from sqlalchemy.orm import Session

from . import repo_identifier
from ..models.progress_sink import ProgressSink

logger = logging.getLogger(__name__)

_PENDING = "progress_sink_pending"
TIMEOUT = 15.0


class SinkError(Exception):
    pass


# ── queueing ────────────────────────────────────────────────────────────────────


def _workspace_and_repo(db: Session, issue):
    from ..models.repository import Repository
    from ..models.user import User
    from ..models.workspace import Workspace
    repo = db.query(Repository).filter(Repository.id == issue.repository_id).first()
    if repo is None or not repo.workspace_id:
        return None, None, None
    ws = db.query(Workspace).filter(Workspace.id == repo.workspace_id).first()
    owner = db.query(User.username).filter(User.id == repo.owner_id).scalar()
    return ws, repo, owner


def build_payload(event_name: str, ws, repo, owner: str, issue, actor, data: dict) -> dict:
    from ..core.config import settings
    base = (getattr(settings, "FRONTEND_BASE_URL", "") or "").rstrip("/")
    return {
        "id": str(uuid.uuid4()),
        "event": event_name,
        "workspace": ws.slug if ws else None,
        "repo": f"{owner}/{repo.name}" if repo else None,
        "issue": {"number": issue.number, "title": issue.title, "status": issue.status,
                  "url": (f"{base}{repo_identifier.issue_path(issue, owner, repo.name)}" if base and repo else None)},
        "actor": {"username": getattr(actor, "username", None),
                  "type": getattr(actor, "user_type", "human")} if actor is not None else None,
        "at": datetime.now(timezone.utc).isoformat(),
        **(data or {}),
    }


def queue(db: Session, event_name: str, issue, actor, data: dict) -> None:
    """Park a journal event for every enabled sink subscribed to it; sent after commit."""
    try:
        ws, repo, owner = _workspace_and_repo(db, issue)
        if ws is None:
            return
        sinks = db.query(ProgressSink).filter(ProgressSink.workspace_id == ws.id,
                                              ProgressSink.enabled.is_(True)).all()
        targets = [s for s in sinks if event_name in (s.events or [])]
        if not targets:
            return
        payload = build_payload(event_name, ws, repo, owner, issue, actor, data)
        pending = db.info.setdefault(_PENDING, [])
        for s in targets:
            pending.append((str(s.id), payload))
    except Exception:  # forwarding must never break the journal write
        logger.debug("progress sink queue failed", exc_info=True)


@event.listens_for(Session, "after_commit")
def _after_commit(session):
    pending = session.info.pop(_PENDING, None)
    if pending:
        for sink_id, payload in pending:
            _enqueue(sink_id, payload)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session):
    session.info.pop(_PENDING, None)


def _enqueue(sink_id: str, payload: dict) -> None:
    def _send():
        try:
            from ..tasks.progress_sink_tasks import deliver_progress_event
            deliver_progress_event.delay(sink_id, payload)
        except Exception:
            logger.debug("could not enqueue progress sink delivery %s", sink_id, exc_info=True)
    threading.Thread(target=_send, daemon=True).start()


# ── delivery ────────────────────────────────────────────────────────────────────


def auth_of(sink: ProgressSink) -> dict:
    from ..core.crypto import decrypt_secret
    if not sink.auth_encrypted:
        return {}
    try:
        return json.loads(decrypt_secret(sink.auth_encrypted) or "{}")
    except Exception:
        return {}


def _auth_headers(auth: dict) -> dict:
    if auth.get("type") == "bearer" and auth.get("token"):
        return {"Authorization": f"Bearer {auth['token']}"}
    if auth.get("type") == "header" and auth.get("name") and auth.get("value"):
        return {auth["name"]: auth["value"]}
    return {}


def remap(payload: dict, arg_map: Optional[dict]) -> dict:
    """Rename top-level payload fields for the target tool: ``{"summary": "note"}`` sends summary as
    ``note``. Unmapped fields pass through; mapping a field to null drops it."""
    if not arg_map:
        return payload
    out = {}
    for k, v in payload.items():
        if k in arg_map:
            if arg_map[k]:
                out[arg_map[k]] = v
        else:
            out[k] = v
    return out


def _parse_rpc(resp: httpx.Response, want_id: int) -> dict:
    """A JSON-RPC response from a Streamable-HTTP MCP server — plain JSON or an SSE stream."""
    ctype = resp.headers.get("content-type", "")
    if "text/event-stream" in ctype:
        for line in resp.text.splitlines():
            if line.startswith("data:"):
                try:
                    msg = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if msg.get("id") == want_id:
                    return msg
        raise SinkError("No response in the MCP event stream")
    try:
        return resp.json()
    except ValueError:
        raise SinkError(f"MCP server returned non-JSON (HTTP {resp.status_code})")


def call_mcp_tool(url: str, tool: str, arguments: dict, headers: dict, *, client: Optional[httpx.Client] = None) -> dict:
    """Minimal MCP client: initialize → notifications/initialized → tools/call. Returns the result."""
    base = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **headers}
    own = client is None
    client = client or httpx.Client(timeout=TIMEOUT)
    try:
        init = client.post(url, headers=base, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "atlas-progress-sink", "version": "1"}}})
        if init.status_code >= 400:
            raise SinkError(f"MCP initialize failed: HTTP {init.status_code} {init.text[:200]}")
        msg = _parse_rpc(init, 1)
        if msg.get("error"):
            raise SinkError(f"MCP initialize error: {msg['error'].get('message')}")
        sess = init.headers.get("mcp-session-id")
        h = dict(base, **({"Mcp-Session-Id": sess} if sess else {}))
        client.post(url, headers=h, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        resp = client.post(url, headers=h, json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})
        if resp.status_code >= 400:
            raise SinkError(f"MCP tools/call failed: HTTP {resp.status_code} {resp.text[:200]}")
        msg = _parse_rpc(resp, 2)
        if msg.get("error"):
            raise SinkError(f"MCP tool error: {msg['error'].get('message')}")
        result = msg.get("result") or {}
        if result.get("isError"):
            text = " ".join(c.get("text", "") for c in result.get("content", []) if isinstance(c, dict))
            raise SinkError(f"MCP tool reported an error: {text[:300] or 'no detail'}")
        return result
    finally:
        if own:
            client.close()


def post_webhook(url: str, payload: dict, auth: dict, *, client: Optional[httpx.Client] = None) -> None:
    body = json.dumps(payload, separators=(",", ":")).encode()
    secret = (auth.get("token") or auth.get("value") or "").encode()
    headers = {"Content-Type": "application/json", **_auth_headers(auth)}
    if secret:
        headers["X-Atlas-Signature"] = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
    own = client is None
    client = client or httpx.Client(timeout=TIMEOUT)
    try:
        r = client.post(url, content=body, headers=headers)
        if r.status_code >= 400:
            raise SinkError(f"Webhook returned HTTP {r.status_code}: {r.text[:200]}")
    finally:
        if own:
            client.close()


def deliver(db: Session, sink: ProgressSink, payload: dict, *, client: Optional[httpx.Client] = None) -> None:
    """Send one payload to one sink; records last_delivery_at / last_error. Raises SinkError."""
    from sqlalchemy import func
    auth = auth_of(sink)
    try:
        if sink.kind == "webhook":
            post_webhook(sink.endpoint_url, payload, auth, client=client)
        else:
            call_mcp_tool(sink.endpoint_url, sink.tool_name or "record_progress",
                          remap(payload, sink.arg_map), _auth_headers(auth), client=client)
    except SinkError as e:
        sink.last_error = str(e)[:1000]
        db.commit()
        raise
    except httpx.HTTPError as e:
        sink.last_error = f"Could not reach the sink: {e}"[:1000]
        db.commit()
        raise SinkError(sink.last_error)
    sink.last_delivery_at = func.now()
    sink.last_error = None
    db.commit()


def sample_payload(ws_slug: str) -> dict:
    return {"id": str(uuid.uuid4()), "event": "progress", "workspace": ws_slug, "repo": "example/repo",
            "issue": {"number": 1, "title": "Test event from Atlas", "status": "in_progress", "url": None},
            "actor": {"username": "atlas", "type": "system"}, "at": datetime.now(timezone.utc).isoformat(),
            "summary": "This is a test event sent from Atlas to check the progress sink.",
            "step": None, "plan": None, "test": True}
