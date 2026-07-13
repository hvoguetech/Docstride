"""Linked Pull Request related Pydantic schemas."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field
import uuid


class LinkedPRCreate(BaseModel):
    """Schema for linking a pull request to an issue.

    ``issue_id`` is optional: the route already resolves the issue from
    (owner, repo, number), so agents that only hold an issue number can omit it.
    When provided it must match the resolved issue (a guard against mismatched ids)."""
    issue_id: Optional[uuid.UUID] = None
    github_pr_number: int = Field(..., gt=0)
    github_pr_url: str = Field(..., max_length=500)
    title: str = Field(..., max_length=500)
    state: str = Field(default="open", pattern="^(open|closed|merged)$")
    author: Optional[str] = Field(None, max_length=100)
    branch: Optional[str] = Field(None, max_length=255)


class LinkedPRResponse(BaseModel):
    """Schema for linked pull request response."""
    id: uuid.UUID
    issue_id: uuid.UUID
    repository_id: uuid.UUID
    github_pr_number: int
    github_pr_url: str
    title: str
    state: str
    author: Optional[str] = None
    branch: Optional[str] = None
    ci_status: Optional[str] = None
    created_at: datetime
    merged_at: Optional[datetime] = None

    # Spec provenance (atlas #180): which spec + revision this PR was built against.
    # spec_document_id / spec_revision_id are stored columns; spec_revision_number and
    # spec_is_stale are derived at serialization time (None when the PR has no linked spec).
    spec_document_id: Optional[uuid.UUID] = None
    spec_revision_id: Optional[uuid.UUID] = None
    spec_revision_number: Optional[int] = None
    spec_is_stale: Optional[bool] = None

    class Config:
        from_attributes = True
