"""Workspace related Pydantic schemas."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, field_validator
import uuid


class WorkspaceCreate(BaseModel):
    """Schema for workspace creation."""
    name: str = Field(..., min_length=1, max_length=100)
    slug: str = Field(..., min_length=1, max_length=100, pattern="^[a-z0-9_-]+$")
    description: Optional[str] = None


class WorkspaceUpdate(BaseModel):
    """Schema for workspace updates."""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    description: Optional[str] = None
    # Default document parser for uploaded docs (atlas #652): 'docling' | 'ai'.
    doc_parser: Optional[str] = None

    @field_validator("doc_parser")
    @classmethod
    def _valid_parser(cls, v):
        if v is not None and v not in ("docling", "ai"):
            raise ValueError("doc_parser must be 'docling' or 'ai'")
        return v


class WorkspaceResponse(BaseModel):
    """Schema for workspace response."""
    id: uuid.UUID
    name: str
    slug: str
    description: Optional[str] = None
    owner_id: uuid.UUID
    doc_parser: Optional[str] = None   # workspace default parser (atlas #652); None ⇒ 'docling'
    business_profile: Optional[dict] = None   # {website, summary} — workspace company context (#656)
    created_at: datetime
    updated_at: datetime
    # In the list only: whether you may put projects in it (owner / admin / agent).
    can_add_projects: Optional[bool] = None

    class Config:
        from_attributes = True


class WorkspaceListResponse(BaseModel):
    """Schema for workspace list response."""
    workspaces: list[WorkspaceResponse]
    total: int
    skip: int
    limit: int
