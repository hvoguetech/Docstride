"""Unified decisions API — the Governance surface's read model.

Read-only list over the ``decisions`` table (agents populate it via transcript capture and the
proposal/spec-MCQ dual-writes — never through this router), scoped to the caller's accessible
repos/workspaces exactly like ``/proposals``. Mounted top-level at ``{API_V1_STR}/decisions``.
The per-run Decisions panel uses ``/runs/{id}/decisions`` (run-access-scoped) instead.
"""

from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.decision import Decision, DECISION_SOURCES, DECISION_STATUSES
from ..schemas.decision import DecisionResponse
# Same governance domain as proposals — reuse its tenant-access helpers rather than a third copy.
from .proposals import _accessible_repo_ids, _accessible_workspace_ids

router = APIRouter()


@router.get("", response_model=list[DecisionResponse])
async def list_decisions(
    repository_id: Optional[uuid.UUID] = Query(None),
    workspace_id: Optional[uuid.UUID] = Query(None),
    run_id: Optional[uuid.UUID] = Query(None),
    source: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List decisions the caller can access (own + accessible repos/workspaces). Newest-decided
    first (undecided/pending last, then by creation)."""
    if source is not None and source not in DECISION_SOURCES:
        raise HTTPException(status_code=422, detail=f"invalid source; one of {list(DECISION_SOURCES)}")
    if status_filter is not None and status_filter not in DECISION_STATUSES:
        raise HTTPException(status_code=422, detail=f"invalid status; one of {list(DECISION_STATUSES)}")

    repo_ids = _accessible_repo_ids(db, current_user)
    ws_ids = _accessible_workspace_ids(db, current_user)

    scope = [Decision.decided_by == current_user.id]
    if repo_ids:
        scope.append(Decision.repository_id.in_(repo_ids))
    if ws_ids:
        scope.append(Decision.workspace_id.in_(ws_ids))

    q = db.query(Decision).filter(or_(*scope))
    if repository_id is not None:
        q = q.filter(Decision.repository_id == repository_id)
    if workspace_id is not None:
        q = q.filter(Decision.workspace_id == workspace_id)
    if run_id is not None:
        q = q.filter(Decision.run_id == run_id)
    if source is not None:
        q = q.filter(Decision.source == source)
    if status_filter is not None:
        q = q.filter(Decision.status == status_filter)

    rows = (
        q.order_by(Decision.decided_at.desc().nullslast(), Decision.created_at.desc())
        .limit(limit)
        .all()
    )
    return [DecisionResponse.model_validate(r) for r in rows]
