"""Semantica ingest trigger — platform superadmin (atlas #620).

Atlas-mediated: extract a workspace's spine and push it to the Semantica graph service. No-op dry-run
(returns node/edge counts) unless SEMANTICA_INGEST_ENABLED + SEMANTICA_URL are configured. Scoped by
workspace_id (one namespace per tenant); gated to platform superadmin (cross-workspace admin action).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..services import semantica_ingest

router = APIRouter()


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
