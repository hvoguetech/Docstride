"""AI-PM proposals — the governance API (atlas #361, Phase 1).

CRUD over the ``proposals`` governance wrapper + a human-gated ``/decide`` endpoint. Anyone with
access (agents included) may PROPOSE; only a HUMAN with access may DECIDE (accept/reject with a
reason) — accountability sits with humans. This is the substrate the Phase-2 trust ladder computes
acceptance rates from, and the record runtime approvals (#351) consume; nothing here auto-acts.

Mounted top-level at ``{API_V1_STR}/proposals`` (like ``/runs``) and scoped by the caller's
accessible repos + workspaces — the nullable ``repository_id``/``workspace_id`` on the row let a
proposal be repo- or workspace-level. Access mirrors ``run_analysis._accessible_repo_ids``
(replicated locally to keep this router free of churny sibling imports); 404 (not 403) on
inaccessible rows so we never confirm a proposal's existence to an unauthorized caller.
"""

from __future__ import annotations

import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..rbac.enforcer import get_user_roles
from ..models.user import User
from ..models.repository import Repository
from ..models.workspace import Workspace
from ..models.proposal import Proposal, PROPOSAL_KINDS, PROPOSAL_STATUSES
from ..schemas.proposal import ProposalCreate, ProposalDecision, ProposalResponse
from ..services.proposal_apply import apply_accepted_proposal

logger = logging.getLogger(__name__)

router = APIRouter()


def _accessible_repo_ids(db: Session, user: User) -> set:
    """Repo ids the caller may see — repos they own + repos in workspaces they're a member of.
    Mirrors run_analysis/fleet._accessible_repo_ids; replicated locally on purpose."""
    ids = {
        rid for (rid,) in db.query(Repository.id).filter(Repository.owner_id == user.id).all()
    }
    for ws in db.query(Workspace).all():
        try:
            if get_user_roles(user.username, ws.slug):
                ids.update(
                    rid for (rid,) in
                    db.query(Repository.id).filter(Repository.workspace_id == ws.id).all()
                )
        except Exception:  # pragma: no cover - RBAC lookup is best-effort
            pass
    return ids


def _accessible_workspace_ids(db: Session, user: User) -> set:
    """Workspace ids the caller may see — owned + any where they hold a role."""
    ids = {
        wid for (wid,) in db.query(Workspace.id).filter(Workspace.owner_id == user.id).all()
    }
    for ws in db.query(Workspace).all():
        try:
            if get_user_roles(user.username, ws.slug):
                ids.add(ws.id)
        except Exception:  # pragma: no cover - RBAC lookup is best-effort
            pass
    return ids


def _require_human(u: User) -> None:
    if getattr(u, "user_type", "human") == "agent":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accountability action: only a human can decide a proposal",
        )


def _require_proposal_access(
    prop: Proposal, repo_ids: set, ws_ids: set, user: User
) -> None:
    """The caller may see a proposal if they proposed it, or it's attributable to a repo/workspace
    they can access. 404 (not 403) so existence isn't confirmed to an unauthorized caller."""
    if prop.proposed_by is not None and prop.proposed_by == user.id:
        return
    if prop.repository_id is not None and prop.repository_id in repo_ids:
        return
    if prop.workspace_id is not None and prop.workspace_id in ws_ids:
        return
    raise HTTPException(status_code=404, detail="Proposal not found")


@router.post("", response_model=ProposalResponse, status_code=status.HTTP_201_CREATED)
async def create_proposal(
    body: ProposalCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Create a proposal (agent or human). Validated by kind + scope + access; stays ``pending``."""
    if body.kind not in PROPOSAL_KINDS:
        raise HTTPException(status_code=422, detail=f"invalid kind; one of {list(PROPOSAL_KINDS)}")
    if body.repository_id is None and body.workspace_id is None:
        raise HTTPException(
            status_code=422, detail="a proposal must name a repository_id or workspace_id"
        )
    if body.repository_id is not None:
        if body.repository_id not in _accessible_repo_ids(db, current_user):
            raise HTTPException(status_code=404, detail="Repository not found")
    if body.workspace_id is not None:
        if body.workspace_id not in _accessible_workspace_ids(db, current_user):
            raise HTTPException(status_code=404, detail="Workspace not found")

    row = Proposal(
        repository_id=body.repository_id,
        workspace_id=body.workspace_id,
        kind=body.kind,
        payload=body.payload,
        rationale=body.rationale,
        status="pending",
        proposed_by=current_user.id,
        expires_at=body.expires_at,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return ProposalResponse.model_validate(row)


@router.get("", response_model=list[ProposalResponse])
async def list_proposals(
    status_filter: Optional[str] = Query(None, alias="status"),
    kind: Optional[str] = Query(None),
    repository_id: Optional[uuid.UUID] = Query(None),
    workspace_id: Optional[uuid.UUID] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List proposals the caller can access (own + accessible repos/workspaces), newest first."""
    if status_filter is not None and status_filter not in PROPOSAL_STATUSES:
        raise HTTPException(status_code=422, detail=f"invalid status; one of {list(PROPOSAL_STATUSES)}")
    if kind is not None and kind not in PROPOSAL_KINDS:
        raise HTTPException(status_code=422, detail=f"invalid kind; one of {list(PROPOSAL_KINDS)}")

    repo_ids = _accessible_repo_ids(db, current_user)
    ws_ids = _accessible_workspace_ids(db, current_user)

    scope = [Proposal.proposed_by == current_user.id]
    if repo_ids:
        scope.append(Proposal.repository_id.in_(repo_ids))
    if ws_ids:
        scope.append(Proposal.workspace_id.in_(ws_ids))

    q = db.query(Proposal).filter(or_(*scope))
    if status_filter is not None:
        q = q.filter(Proposal.status == status_filter)
    if kind is not None:
        q = q.filter(Proposal.kind == kind)
    if repository_id is not None:
        q = q.filter(Proposal.repository_id == repository_id)
    if workspace_id is not None:
        # Workspace-first (atlas #645): a workspace's Governance shows its OWN proposals AND those of its
        # repos (e.g. decomposition_plan). Accessibility is already enforced by the base scope above.
        repo_ids_in_ws = [r[0] for r in
                          db.query(Repository.id).filter(Repository.workspace_id == workspace_id).all()]
        q = q.filter(or_(Proposal.workspace_id == workspace_id,
                         Proposal.repository_id.in_(repo_ids_in_ws)))

    rows = q.order_by(Proposal.created_at.desc()).limit(limit).all()
    return [ProposalResponse.model_validate(r) for r in rows]


@router.get("/{proposal_id}", response_model=ProposalResponse)
async def get_proposal(
    proposal_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    row = db.query(Proposal).filter(Proposal.id == proposal_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Proposal not found")
    _require_proposal_access(
        row, _accessible_repo_ids(db, current_user), _accessible_workspace_ids(db, current_user),
        current_user,
    )
    return ProposalResponse.model_validate(row)


@router.post("/{proposal_id}/decide", response_model=ProposalResponse)
async def decide_proposal(
    proposal_id: uuid.UUID,
    body: ProposalDecision,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Accept or reject a pending proposal. Human-only (accountability). Only ``pending`` proposals
    are decidable; the decision + reason + decider are recorded (a training signal)."""
    _require_human(current_user)
    row = db.query(Proposal).filter(Proposal.id == proposal_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Proposal not found")
    _require_proposal_access(
        row, _accessible_repo_ids(db, current_user), _accessible_workspace_ids(db, current_user),
        current_user,
    )
    if row.status != "pending":
        raise HTTPException(status_code=409, detail=f"proposal already {row.status}")

    # Auto-enact: on accept, carry out the proposal in the SAME transaction, then commit accept +
    # enactment together. The handler validates fully BEFORE it writes anything, so a bad/
    # inapplicable payload raises HTTPException before any mutation (nothing to undo, and we
    # haven't committed) — you can't accept a proposal that can't be carried out. Reject never enacts.
    enacted = None
    if body.decision == "accepted":
        enacted = apply_accepted_proposal(db, row, current_user)

    row.status = body.decision           # "accepted" | "rejected" (Literal-enforced)
    row.decided_by = current_user.id
    row.decision_reason = body.reason
    if enacted is not None:
        row.payload = {**(row.payload or {}), "_enacted": enacted}
    # Mirror the decision into the unified decisions surface (best-effort; must not fail the
    # decision itself). Idempotent by proposal id.
    try:
        from ..services import decision_capture
        decision_capture.record_proposal_decision(db, row)
    except Exception:
        logger.exception("proposal decision mirror failed for proposal %s", row.id)
    db.commit()
    db.refresh(row)
    return ProposalResponse.model_validate(row)
