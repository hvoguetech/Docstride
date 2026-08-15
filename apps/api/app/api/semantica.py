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


# ── Event-driven refresh (atlas #622): keep the graph fresh on change ─────────────────────────────
def _enqueue_reindex(event_type: str, data: dict) -> None:
    """On a change event, enqueue an async debounced reindex of the affected workspace. Gated OFF by
    default; fast + best-effort so it never slows or breaks the emitting request."""
    if not settings.SEMANTICA_AUTO_REINDEX_ENABLED:
        return
    try:
        from ..celery_app import celery
        repo = (data.get("repository") or {}).get("id")
        ws = data.get("workspace_id") or (data.get("workspace") or {}).get("id")
        if not (repo or ws):
            return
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
