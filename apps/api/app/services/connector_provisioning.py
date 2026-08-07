"""Per-workspace Activepieces project provisioning + agent MCP resolver (atlas #506, P3).

Project-per-workspace (P2, #505) makes each workspace its own AP project — the native tenant
boundary. P3 is the *runtime path*: hand a connector-capable agent the workspace's own project MCP,
locked to a safe surface (``ap_run_action`` + reads), so the agent can list connections and run
connector actions in THAT workspace only.

Two responsibilities:
  1. ``get_or_create_ap_project`` — resolve (create-if-missing, adopt-if-tagged) the workspace's AP
     project AND lock its MCP tool surface (idempotent). This is the single provisioning path both
     the connections API and the agent resolver go through.
  2. ``workspace_connector_mcp`` — mint a short-lived project MCP token and return the ready-to-inject
     http MCP server config for an agent run. ``None`` (inert) unless CONNECTOR_AGENTS_ENABLED and AP
     is configured.
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.activepieces_project import ActivepiecesProject
from ..models.workspace import Workspace
from . import activepieces_client as ap

logger = logging.getLogger(__name__)


def get_or_create_ap_project(db: Session, ws: Workspace) -> str:
    """Return this workspace's AP project id, creating the project on first use and locking down its
    MCP tool surface. The mapping row is our source of truth (#503). If the row is missing but AP
    already has a project tagged with this workspace id (``externalId``), adopt it rather than create
    a duplicate. The MCP lockdown is best-effort — a lockdown hiccup must not block connect."""
    row = (
        db.query(ActivepiecesProject)
        .filter(ActivepiecesProject.workspace_id == ws.id)
        .first()
    )
    if row is not None:
        _lock_down(row.ap_project_id)
        return row.ap_project_id

    external_id = str(ws.id)
    ap_project_id = ap.find_project_by_external_id(external_id)
    if not ap_project_id:
        ap_project_id = ap.create_project(
            display_name=f"atlas-ws-{ws.slug}"[:120], external_id=external_id,
        )

    row = ActivepiecesProject(workspace_id=ws.id, ap_project_id=ap_project_id)
    db.add(row)
    db.commit()
    _lock_down(ap_project_id)
    return ap_project_id


def _lock_down(ap_project_id: str) -> None:
    """Best-effort: lock the project's MCP to the safe agent tool surface. Never raises."""
    try:
        ap.provision_project_mcp(ap_project_id)
    except ap.ActivepiecesError as e:  # non-fatal — connections still work; agents may just lack tools
        logger.warning("connector MCP lockdown failed for project %s: %s", ap_project_id, e.detail)


def workspace_connector_mcp(db: Session, ws: Workspace) -> Optional[dict]:
    """The connector MCP server config to inject into a connector-capable agent run for this
    workspace, or ``None`` when the capability is off / AP isn't configured. Mints a fresh short-lived
    token per call (per run). Shape matches the other agent MCP sources:
    ``{"type": "http", "url": ..., "headers": {"Authorization": "Bearer ..."}}``."""
    if not settings.CONNECTOR_AGENTS_ENABLED or not ap.is_configured():
        return None
    project_id = get_or_create_ap_project(db, ws)
    url, token = ap.mint_project_mcp_token(project_id)
    return {"type": "http", "url": url, "headers": {"Authorization": f"Bearer {token}"}}


# Agent-facing allow-list (the ``mcp__connectors__*`` tools a connector-capable agent may call). The
# server key an agent run mounts this MCP under is "connectors", so tool names are prefixed with it.
AGENT_ALLOWED_TOOLS = [f"mcp__connectors__{t}" for t in
                       ("ap_run_action", "ap_list_connections", "ap_research_pieces", "ap_get_piece_props")]


def run_connection_action(db: Session, ws: Workspace, connection, action_name: str,
                          input: Optional[dict] = None) -> dict:
    """Run one action on a specific workspace connection, DETERMINISTICALLY (no LLM, no VM — atlas #506
    scaling C). Resolves the workspace's AP project and invokes ``ap.run_action`` with the connection's
    piece + workspace-namespaced external id. This is the primitive the automation engine calls on a
    trigger. Returns ``{ok, output, error}``. Raises ``ActivepiecesError`` when the engine isn't
    configured / the action fails."""
    if not ap.is_configured():
        raise ap.ActivepiecesError("the connector engine is not configured", status_code=503)
    project_id = get_or_create_ap_project(db, ws)
    return ap.run_action(
        project_id,
        piece_name=connection.piece_name,
        action_name=action_name,
        input=input,
        connection_external_id=connection.ce_external_id,
    )
