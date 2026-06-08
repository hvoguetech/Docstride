"""Group related Pydantic schemas."""

from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field
import uuid

from ..models.group import GroupState


class GroupBase(BaseModel):
    """Base schema for groups."""
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    kind: Optional[str] = Field(None, max_length=50)
    color: Optional[str] = Field(None, pattern="^#[0-9A-Fa-f]{6}$")


class GroupCreate(GroupBase):
    """Schema for group creation."""
    parent_id: Optional[uuid.UUID] = None
    position: int = 0


class GroupUpdate(BaseModel):
    """Schema for group updates."""
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    kind: Optional[str] = Field(None, max_length=50)
    color: Optional[str] = Field(None, pattern="^#[0-9A-Fa-f]{6}$")
    state: Optional[GroupState] = None


class GroupMove(BaseModel):
    """Schema for moving groups."""
    parent_id: Optional[uuid.UUID] = None
    position: int = 0


class GroupResponse(GroupBase):
    """Schema for group response."""
    id: uuid.UUID
    repository_id: uuid.UUID
    parent_id: Optional[uuid.UUID] = None
    state: GroupState
    position: int
    path: str
    created_at: datetime
    updated_at: datetime

    # Computed fields
    issue_count: int = 0
    child_count: int = 0

    class Config:
        from_attributes = True


class GroupTreeNode(GroupResponse):
    """Schema for group tree with children."""
    children: List['GroupTreeNode'] = []


class GroupListResponse(BaseModel):
    """Schema for group list response."""
    groups: List[GroupResponse]
    total: int