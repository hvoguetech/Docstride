"""Workspace related Pydantic schemas."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field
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


class WorkspaceResponse(BaseModel):
    """Schema for workspace response."""
    id: uuid.UUID
    name: str
    slug: str
    description: Optional[str] = None
    owner_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class WorkspaceListResponse(BaseModel):
    """Schema for workspace list response."""
    workspaces: list[WorkspaceResponse]
    total: int
    skip: int
    limit: int
