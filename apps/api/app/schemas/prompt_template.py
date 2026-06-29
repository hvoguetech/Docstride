"""Schemas for the prompt registry."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class PromptTemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    key: str
    scope_type: str
    workspace_id: Optional[uuid.UUID] = None
    repository_id: Optional[uuid.UUID] = None
    version: int
    system_text: str
    user_preamble: Optional[str] = None
    is_active: bool
    note: Optional[str] = None
    created_by_id: Optional[uuid.UUID] = None
    created_at: datetime


class PromptPublish(BaseModel):
    """Publish a new active version of an editable prompt at the addressed scope."""

    system_text: str = Field(..., min_length=1)
    user_preamble: Optional[str] = None
    note: Optional[str] = None


class EffectivePrompt(BaseModel):
    """The prompt a stage would actually use for this scope, + where it resolved from."""

    key: str
    system_text: str
    user_preamble: str = ""
    version: int            # 0 == code default
    scope: str              # repository | workspace | platform | code
    # The override published directly at the requested scope (if any) + its history.
    override: Optional[PromptTemplateResponse] = None
    history: List[PromptTemplateResponse] = []
