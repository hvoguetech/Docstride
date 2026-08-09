"""Connectors API (atlas #504, P2 slice of #503) — the connector catalog for a workspace.

Minimal first slice: proxy the Activepieces CE instance's PUBLIC piece catalog
(``GET {ACTIVEPIECES_URL}/api/v1/pieces``), apply a curated allow-list, and return a clean shape
our Connections page renders. Read-only, workspace-scoped. Per-workspace CONNECTIONS + OAuth
(creating/using a connection) land in P2/#505 behind an admin API key + our mapping table; this
slice just surfaces "what can I connect".

When ``ACTIVEPIECES_URL`` is unset the endpoint returns ``configured: false`` so the UI shows a
graceful "not configured yet" state rather than erroring.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace
from ..models.connector_connection import ConnectorConnection
from ..models.activepieces_project import ActivepiecesProject
from ..services import activepieces_client as ap
from ..services import connector_engine
from ..services import connector_agent
from .agents import _require_human, _require_owner

connectors_ws_router = APIRouter()

# Community/unverified pieces are excluded from the catalog (only officially-supported connectors).
ALLOWED_PIECE_TYPES = {"OFFICIAL"}

# Connector enablement (atlas #506). The full OFFICIAL catalog (~280) is BROWSABLE and, by default,
# ENABLED (connectable + agent-usable). ``CONNECTOR_ALLOWLIST`` narrows that only when you want to:
# a comma-separated key list restricts to those; the sentinel ``"vetted"`` restricts to the curated
# set below; unset or ``"*"`` means all official connectors (the default posture).
_DEFAULT_CONNECTOR_ALLOWLIST: set[str] = {
    "openai", "anthropic-claude", "slack", "gmail", "google-sheets", "google-drive",
    "google-calendar", "google-docs", "notion", "airtable", "github", "gitlab", "discord",
    "telegram-bot", "hubspot", "sendgrid", "twilio", "stripe", "trello", "asana", "clickup",
    "jira-cloud", "todoist", "dropbox", "webhook", "http", "schedule",
}


def _allowed_connector_keys() -> Optional[set[str]]:
    """The enabled-connector allow-list, or ``None`` when everything is enabled.

    Default posture is ALL official connectors enabled — unset env or ``"*"`` → ``None``. To narrow:
    ``"vetted"`` → the curated built-in set; any other value → that comma-separated key list."""
    raw = (settings.CONNECTOR_ALLOWLIST or "").strip()
    if raw in ("", "*"):
        return None
    if raw == "vetted":
        return set(_DEFAULT_CONNECTOR_ALLOWLIST)
    return {k.strip() for k in raw.split(",") if k.strip()}


def _connector_enabled(key: str) -> bool:
    allowed = _allowed_connector_keys()
    return allowed is None or key in allowed


def _ws_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _short_name(piece_name: str) -> str:
    """'@activepieces/piece-google-sheets' → 'google-sheets'."""
    tail = (piece_name or "").rsplit("/", 1)[-1]
    return tail[len("piece-"):] if tail.startswith("piece-") else tail


def _piece_preference(piece: dict) -> tuple:
    """Rank for de-duping two packages that collapse to the same connector key. Some AP instances
    carry a connector twice — a stray ``@activepieces/<name>`` beside the canonical
    ``@activepieces/piece-<name>`` (observed for Cashfree Payments). Prefer the canonical
    ``piece-``-named package, then the higher version."""
    tail = (piece.get("name") or "").rsplit("/", 1)[-1]
    canonical = 1 if tail.startswith("piece-") else 0
    ver = tuple(int("".join(ch for ch in seg if ch.isdigit()) or 0)
                for seg in str(piece.get("version") or "0").split("."))
    return (canonical, ver)


@connectors_ws_router.get("")
async def list_connectors(slug: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user_or_api_key)):
    """The connector catalog available to this workspace (curated). Returns
    ``{configured, connectors: [{key, name, description, logo_url, categories, auth_type,
    actions, triggers}]}``. ``configured=false`` when no Activepieces instance is set."""
    _ws_or_404(slug, db)

    if not (settings.ACTIVEPIECES_URL or "").strip():
        return {"configured": False, "connectors": []}

    try:
        pieces = connector_engine.resolve_connector_engine().list_pieces()
    except Exception:
        # The connector engine is unreachable — degrade gracefully, don't 500 our workspace page.
        return {"configured": True, "reachable": False, "connectors": []}

    # Collapse duplicate short-keys before shaping: some AP instances carry a connector twice — a
    # stray '@activepieces/<name>' beside the canonical '@activepieces/piece-<name>' — which reduce
    # to the same key and would render twice (observed for Cashfree Payments). Keep the canonical,
    # highest-version package per key.
    best: dict[str, dict] = {}
    for p in pieces if isinstance(pieces, list) else []:
        # Officially-supported connectors only (skip community/unverified); pieces without a type are
        # kept (defensive). The full official set stays browsable; the allow-list only gates enabled.
        ptype = p.get("pieceType")
        if ptype and ALLOWED_PIECE_TYPES and ptype not in ALLOWED_PIECE_TYPES:
            continue
        key = _short_name(p.get("name", ""))
        if not key:
            continue
        cur = best.get(key)
        if cur is None or _piece_preference(p) > _piece_preference(cur):
            best[key] = p

    out = []
    for key, p in best.items():
        auth_type, auth_fields = ap.auth_schema(p.get("auth"))   # auth may be a dict or a list
        enabled = _connector_enabled(key)
        is_oauth = auth_type == "OAUTH2"
        out.append({
            "key": key,
            "piece_name": p.get("name"),
            "name": p.get("displayName") or key,
            "description": p.get("description") or "",
            "logo_url": p.get("logoUrl"),
            "categories": p.get("categories") or [],
            "auth_type": auth_type,
            # The connect-form schema — for OAuth2 these are the per-connection client_id/secret the
            # owner supplies before the consent redirect (CE has no platform OAuth app).
            "auth_fields": auth_fields,
            # True → route the UI through the OAuth consent flow (/connector-oauth) instead of a
            # direct form POST.
            "oauth": is_oauth,
            # Enabled = allow-list. Connectable = enabled AND either a form-based auth we POST
            # directly (SECRET_TEXT/CUSTOM_AUTH/BASIC_AUTH) OR OAuth2 (via the consent flow).
            "enabled": enabled,
            "connectable": enabled and bool(auth_fields)
                           and (auth_type in ap.FORM_AUTH_TYPES or is_oauth),
            "actions": p.get("actions") if isinstance(p.get("actions"), int) else len(p.get("actions") or {}),
            "triggers": p.get("triggers") if isinstance(p.get("triggers"), int) else len(p.get("triggers") or {}),
        })
    out.sort(key=lambda c: c["name"].lower())
    return {"configured": True, "reachable": True, "connectors": out}


# ── connections (atlas #505, P2) — real workspace-scoped SECRET_TEXT connections ──

class CreateConnectionBody(BaseModel):
    connector_key: str          # short piece name, e.g. 'openai'
    piece_name: str             # '@activepieces/piece-openai'
    display_name: str
    auth_type: Optional[str] = None    # SECRET_TEXT | CUSTOM_AUTH | BASIC_AUTH (default SECRET_TEXT)
    fields: Optional[dict] = None      # credential form values keyed by field name (multi-field auth)
    secret: Optional[str] = None       # back-compat single-secret payload (SECRET_TEXT)


def _conn_dict(c: ConnectorConnection) -> dict:
    return {
        "id": str(c.id), "connector_key": c.connector_key, "piece_name": c.piece_name,
        "display_name": c.display_name, "created_at": c.created_at.isoformat() if c.created_at else None,
    }


@connectors_ws_router.get("/connections")
async def list_connections(slug: str, db: Session = Depends(get_db),
                           current_user: User = Depends(get_current_user_or_api_key)):
    """This workspace's connections — from OUR mapping table (the tenant boundary), never the raw
    CE list. Read-only."""
    ws = _ws_or_404(slug, db)
    rows = connector_engine.resolve_connector_engine().list_connections(db, ws)
    return {"configured": ap.is_configured(), "connections": [_conn_dict(c) for c in rows]}


@connectors_ws_router.post("/connections", status_code=status.HTTP_201_CREATED)
async def create_connection(slug: str, body: CreateConnectionBody, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    """Create a real form-based connection for this workspace (SECRET_TEXT / CUSTOM_AUTH / BASIC_AUTH).
    Human + workspace-owner only. The credentials go to CE (validated + encrypted there); we store only
    the mapping. The CE ``externalId`` is workspace-namespaced so it can never collide with or be reached
    by another workspace."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    if not ap.is_configured():
        raise HTTPException(status_code=503, detail="The connector engine is not configured")
    if not _connector_enabled(body.connector_key):
        raise HTTPException(status_code=403, detail="This connector isn’t enabled for use")

    auth_type = (body.auth_type or "SECRET_TEXT").upper()
    if auth_type not in ap.FORM_AUTH_TYPES:
        raise HTTPException(status_code=422, detail="This connector can’t be connected with a key/form")
    fields = dict(body.fields or {})
    if not fields and body.secret is not None:      # back-compat single-secret payload
        fields = {"secret_text": body.secret}
    if not fields or any(not str(v).strip() for v in fields.values()):
        raise HTTPException(status_code=422, detail="All fields are required")

    try:
        row = connector_engine.resolve_connector_engine().create_connection(
            db, ws, connector_key=body.connector_key, piece_name=body.piece_name,
            display_name=body.display_name.strip() or body.connector_key,
            auth_type=auth_type, fields=fields, created_by_id=current_user.id,
        )
    except ap.ActivepiecesError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)
    return _conn_dict(row)


@connectors_ws_router.delete("/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(slug: str, connection_id: str, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    """Disconnect: delete the CE connection + our mapping row. Human + owner only. Scoped to this
    workspace (the mapping row must belong to it), so no cross-tenant delete is possible."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    row = (
        db.query(ConnectorConnection)
        .filter(ConnectorConnection.workspace_id == ws.id, ConnectorConnection.id == connection_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    connector_engine.resolve_connector_engine(row.engine).delete_connection(db, ws, row)
    return


class RunActionBody(BaseModel):
    action_name: str            # the piece action to run, e.g. 'ask_chatgpt'
    input: Optional[dict] = None  # action parameters


@connectors_ws_router.post("/connections/{connection_id}/run")
def run_connection_action(slug: str, connection_id: str, body: RunActionBody,
                          db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    """Run ONE action on a connection DETERMINISTICALLY — no LLM, no VM (atlas #506 scaling C). Human +
    owner. This is the cheap, high-volume execution path (the automation engine will call the same
    ``connector_provisioning.run_connection_action`` with an agent/service principal + a capability
    check). Synchronous (AP polls the run) → a sync ``def`` so FastAPI threadpools it. Returns
    ``{ok, output, error}``."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    if not body.action_name.strip():
        raise HTTPException(status_code=422, detail="action_name is required")
    row = (
        db.query(ConnectorConnection)
        .filter(ConnectorConnection.workspace_id == ws.id, ConnectorConnection.id == connection_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    try:
        return connector_engine.resolve_connector_engine(row.engine).run_action(
            db, ws, row, body.action_name.strip(), body.input)
    except ap.ActivepiecesError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)


@connectors_ws_router.get("/connections/{connection_id}/actions")
async def list_connection_actions(slug: str, connection_id: str, db: Session = Depends(get_db),
                                  current_user: User = Depends(get_current_user_or_api_key)):
    """The actions + input schema for this connection's piece (atlas #534) — powers the pipeline
    connector-node config panel. Read-only, workspace-scoped."""
    ws = _ws_or_404(slug, db)
    row = (
        db.query(ConnectorConnection)
        .filter(ConnectorConnection.workspace_id == ws.id, ConnectorConnection.id == connection_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    try:
        actions = connector_engine.resolve_connector_engine(row.engine).list_actions(db, ws, row)
    except ap.ActivepiecesError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)
    return {"connector_key": row.connector_key, "piece_name": row.piece_name, "actions": actions}


# ── agent connector access (atlas #506, P3) ──

@connectors_ws_router.get("/agent-mcp")
async def agent_connector_mcp_status(slug: str, db: Session = Depends(get_db),
                                     current_user: User = Depends(get_current_user)):
    """Readiness of the per-workspace connector MCP that a connector-capable agent consumes. Read-only
    (never mints a token or provisions a project — reports state only). Human + owner. The safe tool
    surface an agent gets is fixed (``ap_run_action`` + reads); the token is minted per run in-process
    via ``connector_provisioning.workspace_connector_mcp``, never returned here."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    row = (
        db.query(ActivepiecesProject)
        .filter(ActivepiecesProject.workspace_id == ws.id)
        .first()
    )
    return {
        "configured": ap.is_configured(),
        "enabled": bool(settings.CONNECTOR_AGENTS_ENABLED),
        "provisioned": row is not None,          # a per-workspace AP project exists (created on 1st connect)
        "ap_project_id": row.ap_project_id if row else None,
        "safe_tools": ap.AGENT_SAFE_TOOLS,       # the only tools an agent may run in this workspace
    }


class ConnectorAgentRunBody(BaseModel):
    instruction: str            # what the agent should do using this workspace's connectors


@connectors_ws_router.post("/agent-run")
def run_connector_agent(slug: str, body: ConnectorAgentRunBody, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    """Run a one-shot connector task in a Freestyle VM using THIS workspace's connectors (atlas #506
    P3). Human + owner; gated by ``CONNECTOR_AGENTS_ENABLED``. Synchronous (a VM turn) — returns the
    agent's reply + the connector tool-call trace (proof it reached the workspace's apps). Sync ``def``
    so FastAPI runs it in a threadpool (the VM turn blocks up to the turn timeout)."""
    _require_human(current_user)
    ws = _ws_or_404(slug, db)
    _require_owner(ws, current_user)
    if not settings.CONNECTOR_AGENTS_ENABLED:
        raise HTTPException(status_code=503, detail="Connector agents are not enabled")
    if not body.instruction.strip():
        raise HTTPException(status_code=422, detail="An instruction is required")
    result = connector_agent.run_connector_turn(db, ws, body.instruction.strip())
    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=result.get("error") or "connector agent run failed")
    return {"ok": True, "reply": result.get("reply"), "tool_calls": result.get("tool_calls")}
