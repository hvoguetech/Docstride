"""Repository related Pydantic schemas."""

from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field, field_validator
import uuid

from ..models.repository import RepositoryVisibility
from ..models.ci import CI_STAGES, CI_GATE_MODES
from .auth import UserResponse


def _validate_ci_stages(value: Optional[List[str]]) -> Optional[List[str]]:
    if value is None:
        return value
    invalid = [s for s in value if s not in CI_STAGES]
    if invalid:
        raise ValueError(f"invalid CI stage(s) {invalid}; allowed: {list(CI_STAGES)}")
    return value


def _validate_gate_mode(value: Optional[str]) -> Optional[str]:
    if value is not None and value not in CI_GATE_MODES:
        raise ValueError(f"invalid ci_gate_mode {value!r}; allowed: {list(CI_GATE_MODES)}")
    return value


class RepositoryCreate(BaseModel):
    """Schema for repository creation."""
    name: str = Field(..., min_length=1, max_length=100, pattern="^[a-zA-Z0-9_-]+$")
    description: Optional[str] = None
    visibility: RepositoryVisibility = RepositoryVisibility.PRIVATE
    # Put the project in a workspace so the whole org (every full-access member) can reach
    # it — not just the creator. Omit for a personal, owner-only project.
    workspace_id: Optional[uuid.UUID] = None
    github_owner: Optional[str] = Field(None, max_length=100)
    github_repo: Optional[str] = Field(None, max_length=100)
    github_url: Optional[str] = Field(None, max_length=500)


class RepositoryUpdate(BaseModel):
    """Schema for repository updates."""
    name: Optional[str] = Field(None, min_length=1, max_length=100, pattern="^[a-zA-Z0-9_-]+$")
    description: Optional[str] = None
    visibility: Optional[RepositoryVisibility] = None
    # Attach to (or move into) a workspace, or null to detach back to owner-only.
    workspace_id: Optional[uuid.UUID] = None
    github_owner: Optional[str] = Field(None, max_length=100)
    github_repo: Optional[str] = Field(None, max_length=100)
    github_url: Optional[str] = Field(None, max_length=500)
    # CI/CD quality-gate config (c6g.2). ci_ingest_secret is intentionally NOT
    # settable here — it is provisioned via the dedicated CI ingest endpoints.
    required_ci_stages: Optional[List[str]] = None
    ci_gate_mode: Optional[str] = None

    _v_stages = field_validator("required_ci_stages")(_validate_ci_stages)
    _v_mode = field_validator("ci_gate_mode")(_validate_gate_mode)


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
    required_ci_stages: Optional[List[str]] = None
    ci_gate_mode: Optional[str] = None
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