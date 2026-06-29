"""Schemas for advisory spec attribute quality scores."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict


class SpecQualityScoreResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    revision_id: uuid.UUID
    attribute: str
    score: int
    rationale: Optional[str] = None
    evidence_span: Optional[str] = None
    span_verified: bool
    model: Optional[str] = None
    prompt_key: Optional[str] = None
    prompt_version: Optional[int] = None
    prompt_scope: Optional[str] = None
    scored_at: datetime


class SpecQualityReport(BaseModel):
    """The latest revision's scores plus a convenience aggregate (unweighted mean)."""

    document_id: uuid.UUID
    revision_id: Optional[uuid.UUID] = None
    aggregate: Optional[int] = None  # mean of attribute scores, None when unscored
    scores: List[SpecQualityScoreResponse] = []
