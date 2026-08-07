"""Schemas for agent pipelines (atlas #377)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class PipelineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str = ""
    graph: dict = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class PipelineCreate(BaseModel):
    name: str
    description: str = ""
    graph: dict = Field(default_factory=dict)


class PipelineUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    graph: Optional[dict] = None


class RunPipelineRequest(BaseModel):
    # Optional target spec (spec pipelines). Omit for a general (doc-less) run — atlas #536.
    document_id: Optional[uuid.UUID] = None
    # Optional pipeline-level goal/payload, exposed to nodes as {{ input }}.
    input: Optional[str] = None


class PipelineRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    pipeline_id: uuid.UUID
    document_id: Optional[uuid.UUID] = None
    repository_id: Optional[uuid.UUID] = None
    status: str
    cursor: int = 0
    node_states: list = Field(default_factory=list)
    gate_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime
