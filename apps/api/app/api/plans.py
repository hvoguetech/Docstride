"""Working-memory plan API — the agent's live task plan for an issue (atlas #259).

GET/PUT the current plan (ordered steps, each todo|doing|done) for an issue. Writing is
execution work, so agents (API key) may do it — this is the agent maintaining its own working
state, not a governed/accountability action. One plan per issue; PUT replaces it in place.
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.issue import Issue
from ..models.run_plan import RunPlan, STEP_STATUSES
from ..models.user import User
from .documents import get_repository_or_404

router = APIRouter()


class PlanStep(BaseModel):
    text: str
    status: str = "todo"

    @field_validator("status")
    @classmethod
    def _v_status(cls, v: str) -> str:
        if v not in STEP_STATUSES:
            raise ValueError(f"invalid step status {v!r}; one of {list(STEP_STATUSES)}")
        return v


class PlanRequest(BaseModel):
    steps: List[PlanStep] = []
    run_id: Optional[str] = None


class PlanResponse(BaseModel):
    issue_number: int
    steps: List[PlanStep] = []
    updated_at: Optional[str] = None


def _issue_or_404(owner: str, repo: str, number: int, db: Session, user: User) -> Issue:
    repository = get_repository_or_404(owner, repo, db, user)
    issue = db.query(Issue).filter(Issue.repository_id == repository.id, Issue.number == number).first()
    if issue is None:
        raise HTTPException(status_code=404, detail="Issue not found")
    return issue


@router.get("", response_model=PlanResponse)
async def get_plan(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user_or_api_key)):
    """The issue's current working plan (empty when none has been written yet)."""
    issue = _issue_or_404(owner, repo, number, db, current_user)
    plan = db.query(RunPlan).filter(RunPlan.issue_id == issue.id).first()
    return PlanResponse(
        issue_number=number,
        steps=[PlanStep(**s) for s in (plan.steps if plan else [])],
        updated_at=str(plan.updated_at) if plan and plan.updated_at else None,
    )


@router.put("", response_model=PlanResponse)
async def put_plan(owner: str, repo: str, number: int, body: PlanRequest,
                   db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user_or_api_key)):
    """Replace the issue's working plan with ``steps`` (upsert)."""
    issue = _issue_or_404(owner, repo, number, db, current_user)
    steps = [s.model_dump() for s in body.steps]
    plan = db.query(RunPlan).filter(RunPlan.issue_id == issue.id).first()
    if plan is None:
        plan = RunPlan(issue_id=issue.id, repository_id=issue.repository_id)
        db.add(plan)
    plan.steps = steps
    plan.updated_by_id = current_user.id
    if body.run_id:
        plan.run_id = body.run_id
    db.commit()
    db.refresh(plan)
    return PlanResponse(issue_number=number, steps=[PlanStep(**s) for s in plan.steps],
                        updated_at=str(plan.updated_at) if plan.updated_at else None)
