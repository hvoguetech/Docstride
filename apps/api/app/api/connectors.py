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

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.workspace import Workspace

connectors_ws_router = APIRouter()

# Curated allow-list for the spike — a small vetted set rather than all ~9,900 pieces (the
# attack-surface reduction from #503 L4). Match is by the piece's short name (after the last '/',
# minus the 'piece-' prefix). Empty set here would mean "allow all"; we keep it curated.
ALLOWED_CONNECTORS = {
    "slack", "gmail", "github", "google-sheets", "google-drive", "google-calendar",
    "notion", "linear", "jira-cloud", "discord", "microsoft-teams", "hubspot",
    "stripe", "sendgrid", "openai", "anthropic-claude", "webhook", "http",
}


def _ws_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _short_name(piece_name: str) -> str:
    """'@activepieces/piece-google-sheets' → 'google-sheets'."""
    tail = (piece_name or "").rsplit("/", 1)[-1]
    return tail[len("piece-"):] if tail.startswith("piece-") else tail


@connectors_ws_router.get("")
async def list_connectors(slug: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user_or_api_key)):
    """The connector catalog available to this workspace (curated). Returns
    ``{configured, connectors: [{key, name, description, logo_url, categories, auth_type,
    actions, triggers}]}``. ``configured=false`` when no Activepieces instance is set."""
    _ws_or_404(slug, db)

    base = (settings.ACTIVEPIECES_URL or "").rstrip("/")
    if not base:
        return {"configured": False, "connectors": []}

    try:
        resp = httpx.get(f"{base}/api/v1/pieces", timeout=15)
        resp.raise_for_status()
        pieces = resp.json()
    except Exception:
        # The connector engine is unreachable — degrade gracefully, don't 500 our workspace page.
        return {"configured": True, "reachable": False, "connectors": []}

    out = []
    for p in pieces if isinstance(pieces, list) else []:
        key = _short_name(p.get("name", ""))
        if ALLOWED_CONNECTORS and key not in ALLOWED_CONNECTORS:
            continue
        auth = p.get("auth") or {}
        out.append({
            "key": key,
            "name": p.get("displayName") or key,
            "description": p.get("description") or "",
            "logo_url": p.get("logoUrl"),
            "categories": p.get("categories") or [],
            "auth_type": (auth.get("type") if isinstance(auth, dict) else None),
            "actions": p.get("actions") if isinstance(p.get("actions"), int) else len(p.get("actions") or {}),
            "triggers": p.get("triggers") if isinstance(p.get("triggers"), int) else len(p.get("triggers") or {}),
        })
    out.sort(key=lambda c: c["name"].lower())
    return {"configured": True, "reachable": True, "connectors": out}
