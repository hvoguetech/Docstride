"""Repository related Pydantic schemas."""

from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field
import uuid

from ..models.repository import RepositoryVisibility
from .auth import UserResponse


class RepositoryCreate(BaseModel):
    """Schema for repository creation."""
    name: str = Field(..., min_length=1, max_length=100, pattern="^[a-zA-Z0-9_-]+$")
    description: Optional[str] = None
    visibility: RepositoryVisibility = RepositoryVisibility.PRIVATE
    github_owner: Optional[str] = Field(None, max_length=100)
    github_repo: Optional[str] = Field(None, max_length=100)
    github_url: Optional[str] = Field(None, max_length=500)


class RepositoryUpdate(BaseModel):
    """Schema for repository updates."""
    name: Optional[str] = Field(None, min_length=1, max_length=100, pattern="^[a-zA-Z0-9_-]+$")
    description: Optional[str] = None
    visibility: Optional[RepositoryVisibility] = None
    github_owner: Optional[str] = Field(None, max_length=100)
    github_repo: Optional[str] = Field(None, max_length=100)
    github_url: Optional[str] = Field(None, max_length=500)


class RepositoryResponse(BaseModel):
    """Schema for repository response."""
    id: uuid.UUID
    owner_id: uuid.UUID
    name: str
    description: Optional[str] = None
    visibility: RepositoryVisibility
    workspace_id: Optional[uuid.UUID] = None
    github_owner: Optional[str] = None
    github_repo: Optional[str] = None
    github_url: Optional[str] = None
    github_default_branch: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    owner: Optional[UserResponse] = None

    class Config:
        from_attributes = True


class RepositoryListResponse(BaseModel):
    """Schema for repository list response."""
    repositories: List[RepositoryResponse]
    total: int
    skip: int
    limit: int