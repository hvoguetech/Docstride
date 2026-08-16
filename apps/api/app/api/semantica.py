"""Semantica ingest trigger — platform superadmin (atlas #620).

Atlas-mediated: extract a workspace's spine and push it to the Semantica graph service. No-op dry-run
(returns node/edge counts) unless SEMANTICA_INGEST_ENABLED + SEMANTICA_URL are configured. Scoped by
workspace_id (one namespace per tenant); gated to platform superadmin (cross-workspace admin action).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

import logging

from ..core.config import settings
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..services import semantica_ingest
from ..services.event_bus import event_bus

logger = logging.getLogger(__name__)
router = APIRouter()


# ── Event-driven refresh (atlas #622 / #631): keep the graph fresh on change ──────────────────────
def _entity_from(data: dict):
    """Derive the changed (kind, entity_id) from an event payload → drives entity-grain incremental
    reindex (#631). Falls through to workspace reindex when no entity id is present."""
    for key, kind in (("document", "doc"), ("issue", "issue"), ("decision", "decision")):
        ent = data.get(key)
        if isinstance(ent, dict) and ent.get("id"):
            return kind, str(ent["id"])
    return None, None


def _enqueue_reindex(event_type: str, data: dict) -> None:
    """On a change event, enqueue an async debounced reindex of the affected entity (incremental, #631)
    or workspace (fallback). Gated OFF by default; fast + best-effort so it never slows/breaks the
    emitting request."""
    if not settings.SEMANTICA_AUTO_REINDEX_ENABLED:
        return
    try:
        from ..celery_app import celery
        repo = (data.get("repository") or {}).get("id")
        ws = data.get("workspace_id") or (data.get("workspace") or {}).get("id")
        kind, entity_id = _entity_from(data)
        if settings.SEMANTICA_INCREMENTAL_ENABLED and kind and entity_id:
            celery.send_task("semantica.reindex_entity",
                             kwargs={"kind": kind, "entity_id": entity_id,
                                     "workspace_id": ws, "repository_id": repo}, countdown=30)
        elif repo or ws:
            celery.send_task("semantica.reindex_workspace",
                             kwargs={"workspace_id": ws, "repository_id": repo}, countdown=30)
    except Exception as exc:
        logger.warning("semantica auto-reindex enqueue failed (%s): %s", event_type, exc)


for _evt in ("document_revised", "document_unlocked", "issue_created", "issue_closed",
             "issue_state_changed", "decision_decided"):
    event_bus.on(_evt, _enqueue_reindex)


def _require_superadmin(current_user: User) -> None:
    if not getattr(current_user, "is_superadmin", False):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Platform superadmin only")


@router.post("/reindex/{workspace_id}")
async def reindex_workspace(
    workspace_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Re-extract + push one workspace's artifact graph to Semantica (dry-run when disabled)."""
    _require_superadmin(current_user)
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return semantica_ingest.reindex_workspace(db, str(ws.id))


@router.get("/freshness")
async def freshness(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Graph freshness/staleness per non-empty workspace (atlas #631) — the read-model surface for the
    freshness SLO. Any workspace past SEMANTICA_FRESHNESS_SLO_SECS (or never reindexed) is flagged."""
    _require_superadmin(current_user)
    from sqlalchemy import text
    from ..tasks.semantica_tasks import get_freshness
    rows = db.execute(text(
        "select w.id from workspaces w where exists "
        "(select 1 from repositories r where r.workspace_id = w.id) "
        "or exists (select 1 from documents d where d.workspace_id = w.id)")).fetchall()
    items = [get_freshness(str(wid)) for (wid,) in rows]
    return {"slo_secs": settings.SEMANTICA_FRESHNESS_SLO_SECS,
            "workspaces": len(items),
            "breached": sum(1 for i in items if i["breached"]),
            "items": sorted(items, key=lambda i: -(i["staleness_secs"] or 1 << 62))}
