"""Schemas for custom spec pipeline graphs (atlas #436)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class SpecPipelineGraphResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str = ""
    graph: dict = Field(default_factory=dict)
    is_active: bool = False
    created_at: datetime
    updated_at: datetime


class SpecPipelineGraphCreate(BaseModel):
    name: str
    description: str = ""
    graph: dict = Field(default_factory=dict)
    from_builtin: Optional[str] = None   # clone a built-in pipeline's stages into the graph


class SpecPipelineGraphUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    graph: Optional[dict] = None
    is_active: Optional[bool] = None
