"""Schemas for the unified decisions API (Governance surface + per-run panel + collaboration)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class DecisionResponse(BaseModel):
    """A governed decision — the options an agent surfaced + the choice a human made — read by the
    Governance digest and the per-run Decisions panel."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    run_id: Optional[uuid.UUID] = None
    issue_id: Optional[uuid.UUID] = None      # the issue it was made on (issue_question decisions)
    source: str
    source_ref: Optional[str] = None
    header: Optional[str] = None
    prompt: str
    options: Optional[list] = None            # [{label, description, preview}]
    multi_select: bool = False
    chosen: Optional[dict] = None             # {labels: [...], other: "...", notes: "..."}
    rationale: Optional[str] = None
    status: str
    owner_id: Optional[uuid.UUID] = None
    decided_by: Optional[uuid.UUID] = None
    decided_at: Optional[datetime] = None
    created_at: datetime


# ── collaboration (decision-graph plan, Increment 1) ────────────────────────────────────────────

class DecisionApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    user_username: Optional[str] = None
    status: str                               # approved | changes_requested | pending
    comment: Optional[str] = None
    created_at: datetime


class DecisionDetailResponse(DecisionResponse):
    """Single-decision view: the record + denormalized actor names + the stakeholder approvals."""

    owner_username: Optional[str] = None
    decided_by_username: Optional[str] = None
    approvals: list[DecisionApprovalResponse] = Field(default_factory=list)
    approved_count: int = 0
    changes_requested_count: int = 0


class DecisionCreate(BaseModel):
    """Author a human decision-to-make. Repo- OR workspace-scoped (at least one)."""

    prompt: str = Field(min_length=1)         # the question / decision to make
    header: Optional[str] = None              # short label
    options: Optional[list] = None            # [{label, description, preview?}]
    multi_select: bool = False
    rationale: Optional[str] = None
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    owner_username: Optional[str] = None      # accountable owner


class DecisionDecideIn(BaseModel):
    """Record the choice made → marks the decision decided."""

    labels: list[str] = Field(default_factory=list)   # chosen option label(s)
    other: Optional[str] = None                        # free-text "Other"
    notes: Optional[str] = None
    rationale: Optional[str] = None


class DecisionApprovalIn(BaseModel):
    status: str                               # approved | changes_requested (| pending to clear)
    comment: Optional[str] = None


class DecisionOwnerIn(BaseModel):
    owner_username: Optional[str] = None      # null clears the owner
