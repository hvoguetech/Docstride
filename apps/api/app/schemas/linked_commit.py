"""Linked Commit related Pydantic schemas."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field
import uuid


class LinkedCommitCreate(BaseModel):
    """Schema for linking a git commit to an issue.

    ``issue_id`` is optional: the route resolves the issue from (owner, repo, number),
    so agents that hold only an issue number can omit it. When provided it must match
    the resolved issue."""
    issue_id: Optional[uuid.UUID] = None
    commit_sha: str = Field(..., min_length=7, max_length=64)
    message: Optional[str] = None
    author: Optional[str] = Field(None, max_length=255)
    commit_url: Optional[str] = Field(None, max_length=500)
    branch: Optional[str] = Field(None, max_length=255)
    pr_number: Optional[int] = Field(None, gt=0)
    committed_at: Optional[datetime] = None


class LinkedCommitResponse(BaseModel):
    """Schema for linked commit response."""
    id: uuid.UUID
    issue_id: uuid.UUID
    repository_id: uuid.UUID
    commit_sha: str
    message: Optional[str] = None
    author: Optional[str] = None
    commit_url: Optional[str] = None
    branch: Optional[str] = None
    pr_number: Optional[int] = None
    committed_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True
