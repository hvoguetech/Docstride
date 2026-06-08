"""Transition gate Pydantic schemas."""

from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field
import uuid


class GateCondition(BaseModel):
    """A single gate condition."""
    type: str  # document_approved, all_docs_approved, has_linked_pr, has_linked_document, all_comments_resolved, has_assignee
    params: dict = {}


class TransitionGateCreate(BaseModel):
    """Schema for creating a transition gate."""
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    from_state: str = Field(..., min_length=1)
    to_state: str = Field(..., min_length=1)
    conditions: List[dict] = []


class TransitionGateUpdate(BaseModel):
    """Schema for updating a transition gate."""
    name: Optional[str] = None
    description: Optional[str] = None
    from_state: Optional[str] = None
    to_state: Optional[str] = None
    conditions: Optional[List[dict]] = None
    enabled: Optional[bool] = None


class TransitionGateResponse(BaseModel):
    """Schema for transition gate response."""
    id: uuid.UUID
    repository_id: uuid.UUID
    name: str
    description: Optional[str] = None
    from_state: str
    to_state: str
    conditions: List[dict] = []
    enabled: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class CheckTransitionRequest(BaseModel):
    """Schema for checking if a transition is allowed."""
    to_state: str


class CheckTransitionResponse(BaseModel):
    """Schema for transition check result."""
    allowed: bool
    blockers: List[dict] = []
