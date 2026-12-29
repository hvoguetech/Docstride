"""Unified decisions API — the Governance surface's read model.

Read-only list over the ``decisions`` table (agents populate it via transcript capture and the
proposal/spec-MCQ dual-writes — never through this router), scoped to the caller's accessible
repos/workspaces exactly like ``/proposals``. Mounted top-level at ``{API_V1_STR}/decisions``.
The per-run Decisions panel uses ``/runs/{id}/decisions`` (run-access-scoped) instead.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.decision import (
    Decision, DecisionApproval, DECISION_SOURCES, DECISION_STATUSES, APPROVAL_STATUSES,
)
from ..schemas.decision import (
    DecisionResponse, DecisionDetailResponse, DecisionApprovalResponse,
    DecisionCreate, DecisionDecideIn, DecisionApprovalIn, DecisionOwnerIn,
)
# Same governance domain as proposals — reuse its tenant-access helpers rather than a third copy.
from .proposals import _accessible_repo_ids, _accessible_workspace_ids

router = APIRouter()


def _authorize(db: Session, decision: Decision, user: User) -> None:
    """403 unless the caller can act on this decision: it's in an accessible repo/workspace, or they
    own it / made it. Mirrors the list endpoint's scoping."""
    if decision.owner_id == user.id or decision.decided_by == user.id:
        return
    repo_ids = set(_accessible_repo_ids(db, user))
    ws_ids = set(_accessible_workspace_ids(db, user))
    if (decision.repository_id and decision.repository_id in repo_ids) or \
       (decision.workspace_id and decision.workspace_id in ws_ids):
        return
    raise HTTPException(status_code=403, detail="not authorized for this decision")


def _get_decision(db: Session, decision_id: uuid.UUID, user: User) -> Decision:
    d = db.query(Decision).filter(Decision.id == decision_id).first()
    if not d:
        raise HTTPException(status_code=404, detail="decision not found")
    _authorize(db, d, user)
    return d


def _resolve_username(db: Session, username: Optional[str]) -> Optional[uuid.UUID]:
    if not username:
        return None
    u = db.query(User).filter(User.username == username).first()
    if not u:
        raise HTTPException(status_code=422, detail=f"unknown user '{username}'")
    return u.id


def _detail(db: Session, decision: Decision) -> DecisionDetailResponse:
    """Build the single-decision view: record + denormalized actor names + approvals."""
    approvals = (
        db.query(DecisionApproval)
        .filter(DecisionApproval.decision_id == decision.id)
        .order_by(DecisionApproval.created_at).all()
    )
    uids = {a.user_id for a in approvals}
    if decision.owner_id:
        uids.add(decision.owner_id)
    if decision.decided_by:
        uids.add(decision.decided_by)
    names = {u.id: u.username for u in db.query(User).filter(User.id.in_(uids)).all()} if uids else {}

    out = DecisionDetailResponse.model_validate(decision)
    out.owner_username = names.get(decision.owner_id)
    out.decided_by_username = names.get(decision.decided_by)
    out.approvals = [
        DecisionApprovalResponse(
            id=a.id, user_id=a.user_id, user_username=names.get(a.user_id),
            status=a.status, comment=a.comment, created_at=a.created_at,
        )
        for a in approvals
    ]
    out.approved_count = sum(1 for a in approvals if a.status == "approved")
    out.changes_requested_count = sum(1 for a in approvals if a.status == "changes_requested")
    return out


@router.get("", response_model=list[DecisionResponse])
async def list_decisions(
    repository_id: Optional[uuid.UUID] = Query(None),
    workspace_id: Optional[uuid.UUID] = Query(None),
    run_id: Optional[uuid.UUID] = Query(None),
    issue_id: Optional[uuid.UUID] = Query(None),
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
        # Workspace-first (atlas #645): a workspace's Governance shows its OWN decisions AND those of its
        # repos. Accessibility is already enforced by the base scope above.
        from ..models.repository import Repository
        repo_ids_in_ws = [r[0] for r in
                          db.query(Repository.id).filter(Repository.workspace_id == workspace_id).all()]
        q = q.filter(or_(Decision.workspace_id == workspace_id,
                         Decision.repository_id.in_(repo_ids_in_ws)))
    if run_id is not None:
        q = q.filter(Decision.run_id == run_id)
    if issue_id is not None:
        q = q.filter(Decision.issue_id == issue_id)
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


# ── collaboration: author / decide / own / approve (decision-graph plan, Increment 1) ────────────

@router.post("", response_model=DecisionDetailResponse, status_code=201)
async def create_decision(
    body: DecisionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Author a human decision-to-make (``source='manual'``, ``status='pending'``). Repo- or
    workspace-scoped; the caller must be able to access that repo/workspace."""
    if not body.repository_id and not body.workspace_id:
        raise HTTPException(status_code=422, detail="repository_id or workspace_id is required")
    repo_ids = set(_accessible_repo_ids(db, current_user))
    ws_ids = set(_accessible_workspace_ids(db, current_user))
    if body.repository_id and body.repository_id not in repo_ids:
        raise HTTPException(status_code=403, detail="no access to that repository")
    if body.workspace_id and body.workspace_id not in ws_ids:
        raise HTTPException(status_code=403, detail="no access to that workspace")

    # The workspace is the unit (decision-graph plan, B): a repo/product is an optional tag, so a
    # repo-scoped decision also carries its repo's workspace_id → it rolls up to the workspace list.
    workspace_id = body.workspace_id
    if body.repository_id and not workspace_id:
        from ..models.repository import Repository
        repo = db.query(Repository).filter(Repository.id == body.repository_id).first()
        workspace_id = repo.workspace_id if repo else None

    decision = Decision(
        repository_id=body.repository_id,
        workspace_id=workspace_id,
        source="manual",
        header=(body.header or None),
        prompt=body.prompt,
        options=body.options or None,
        multi_select=bool(body.multi_select),
        rationale=body.rationale or None,
        status="pending",
        owner_id=_resolve_username(db, body.owner_username),
    )
    db.add(decision)
    db.commit()
    db.refresh(decision)
    return _detail(db, decision)


@router.get("/{decision_id}", response_model=DecisionDetailResponse)
async def get_decision(
    decision_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """A single decision + its stakeholder approvals — the URL-addressable object."""
    return _detail(db, _get_decision(db, decision_id, current_user))


@router.post("/{decision_id}/decide", response_model=DecisionDetailResponse)
async def decide_decision(
    decision_id: uuid.UUID,
    body: DecisionDecideIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Record the choice → status ``decided``, stamping who/when. Idempotent-ish (re-deciding updates)."""
    d = _get_decision(db, decision_id, current_user)
    if not body.labels and not body.other:
        raise HTTPException(status_code=422, detail="choose at least one option (labels) or provide 'other'")
    d.chosen = {"labels": body.labels, "other": body.other, "notes": body.notes}
    if body.rationale is not None:
        d.rationale = body.rationale
    d.status = "decided"
    d.decided_by = current_user.id
    d.decided_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(d)
    return _detail(db, d)


@router.post("/{decision_id}/reopen", response_model=DecisionDetailResponse)
async def reopen_decision(
    decision_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Send a decided decision back to ``pending`` (new information / scope change)."""
    d = _get_decision(db, decision_id, current_user)
    d.status = "pending"
    d.decided_by = None
    d.decided_at = None
    db.commit()
    db.refresh(d)
    return _detail(db, d)


@router.post("/{decision_id}/assign-owner", response_model=DecisionDetailResponse)
async def assign_owner(
    decision_id: uuid.UUID,
    body: DecisionOwnerIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Set (or clear, with null) the accountable owner."""
    d = _get_decision(db, decision_id, current_user)
    d.owner_id = _resolve_username(db, body.owner_username)
    db.commit()
    db.refresh(d)
    return _detail(db, d)


@router.post("/{decision_id}/approvals", response_model=DecisionDetailResponse)
async def upsert_approval(
    decision_id: uuid.UUID,
    body: DecisionApprovalIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Record the caller's verdict (approve / request changes). One verdict per user — re-voting
    updates it. This is the '@Raj approves' collaboration primitive."""
    if body.status not in APPROVAL_STATUSES:
        raise HTTPException(status_code=422, detail=f"invalid status; one of {list(APPROVAL_STATUSES)}")
    d = _get_decision(db, decision_id, current_user)
    approval = (
        db.query(DecisionApproval)
        .filter(DecisionApproval.decision_id == d.id, DecisionApproval.user_id == current_user.id)
        .first()
    )
    if approval is None:
        approval = DecisionApproval(decision_id=d.id, user_id=current_user.id)
        db.add(approval)
    approval.status = body.status
    approval.comment = body.comment
    db.commit()
    return _detail(db, d)
