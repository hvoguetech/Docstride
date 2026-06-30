"""Pydantic schemas for document categories (per-workspace editorial classification)."""

from datetime import datetime
from typing import Optional
import uuid

from pydantic import BaseModel, Field, field_validator


_VALID_CONTEXT_TYPES = {"durable_knowledge", "decision", "working_state", "transcript"}


class DocumentCategoryResponse(BaseModel):
    """A document category (platform built-in when workspace_id is null)."""
    id: uuid.UUID
    workspace_id: Optional[uuid.UUID] = None
    slug: str
    name: str
    description: Optional[str] = None
    default_context_type: str = "durable_knowledge"
    sort_order: int = 0
    is_builtin: bool = False
    created_at: datetime

    class Config:
        from_attributes = True

    @field_validator("default_context_type", mode="before")
    @classmethod
    def _enum_to_value(cls, v):
        return v.value if hasattr(v, "value") else v


class DocumentCategoryCreate(BaseModel):
    """Create a workspace-scoped category. slug is derived from name when omitted."""
    name: str = Field(..., min_length=1, max_length=120)
    slug: Optional[str] = Field(None, max_length=80, description="Stable key; derived from name if omitted")
    description: Optional[str] = None
    default_context_type: str = Field(
        "durable_knowledge", description="durable_knowledge | decision | working_state | transcript")
    sort_order: int = 0

    @field_validator("default_context_type")
    @classmethod
    def _v_ctype(cls, v: str):
        if v not in _VALID_CONTEXT_TYPES:
            raise ValueError(f"default_context_type must be one of: {sorted(_VALID_CONTEXT_TYPES)}")
        return v


class DocumentCategoryUpdate(BaseModel):
    """Update a workspace category. Built-in categories are not editable."""
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    description: Optional[str] = None
    default_context_type: Optional[str] = None
    sort_order: Optional[int] = None

    @field_validator("default_context_type")
    @classmethod
    def _v_ctype(cls, v):
        if v is not None and v not in _VALID_CONTEXT_TYPES:
            raise ValueError(f"default_context_type must be one of: {sorted(_VALID_CONTEXT_TYPES)}")
        return v
