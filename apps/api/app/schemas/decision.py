"""Schemas for the unified decisions API (Governance surface + per-run panel)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class DecisionResponse(BaseModel):
    """A governed decision — the options an agent surfaced + the choice a human made — read by the
    Governance digest and the per-run Decisions panel."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    run_id: Optional[uuid.UUID] = None
    source: str
    source_ref: Optional[str] = None
    header: Optional[str] = None
    prompt: str
    options: Optional[list] = None            # [{label, description, preview}]
    multi_select: bool = False
    chosen: Optional[dict] = None             # {labels: [...], other: "...", notes: "..."}
    rationale: Optional[str] = None
    status: str
    decided_by: Optional[uuid.UUID] = None
    decided_at: Optional[datetime] = None
    created_at: datetime
