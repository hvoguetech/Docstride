"""Release related Pydantic schemas."""

from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field
import uuid

from ..models.release import ReleaseState


class ReleaseBase(BaseModel):
    """Base schema for releases."""
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = None
    target_date: Optional[datetime] = None


class ReleaseCreate(ReleaseBase):
    """Schema for release creation.

    Pass ``spec_document_id`` to create the release FROM a spec: the release is seeded
    from the spec (``name`` falls back to the doc title), the spec's section-linked
    issues are attached as the release's scope, and the spec document is linked as the
    release's reference. ``name`` is optional when ``spec_document_id`` is given (the
    endpoint enforces "name or spec required")."""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    spec_document_id: Optional[uuid.UUID] = None
    # "New release from specs": several docs → ONE issue for the whole selection, all docs
    # linked as references. Takes precedence over spec_document_id when both are sent.
    spec_document_ids: Optional[List[uuid.UUID]] = None
    # Optional Release Owner at creation. Setting/changing an owner is human-only.
    owner_id: Optional[uuid.UUID] = None


class ReleaseAttachDocuments(BaseModel):
    """Attach several documents to a release. When ``create_issue`` (default), ONE issue is
    created for the whole selection (its body bundles each doc, and it links to all of them);
    otherwise the docs are just linked as references. ``issue_title`` optionally overrides the
    auto-generated title."""
    document_ids: List[uuid.UUID] = Field(..., min_items=1)
    create_issue: bool = True
    issue_title: Optional[str] = Field(None, max_length=255)


class ReleaseUpdate(BaseModel):
    """Schema for release updates."""
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    description: Optional[str] = None
    state: Optional[ReleaseState] = None
    target_date: Optional[datetime] = None
    # Reassign the Release Owner. Human-only (enforced in the endpoint).
    owner_id: Optional[uuid.UUID] = None


class ReleaseShip(BaseModel):
    """Schema for shipping a release."""
    # Override the readiness gate and ship even if the release still has open issues.
    force: bool = False


class ReleaseScopeAction(BaseModel):
    """Lock or open a release's scope. ``note`` is an optional reason recorded on the event."""
    note: Optional[str] = Field(None, max_length=500)


class ReleaseEventResponse(BaseModel):
    """One recorded release lifecycle event (locked | opened | started)."""
    id: uuid.UUID
    event_type: str
    actor_id: Optional[uuid.UUID] = None
    note: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class ReleaseScopeIssue(BaseModel):
    """An issue in a release's scope, with when it entered."""
    number: int
    title: str
    state: str
    release_added_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ReleaseScopeReport(BaseModel):
    """Scope report for a release: what was in scope at start vs added after, plus the
    lock/open history — the shape reports consume."""
    release_id: uuid.UUID
    started_at: Optional[datetime] = None
    scope_locked: bool = False
    scope_locked_at: Optional[datetime] = None
    baseline: List[ReleaseScopeIssue] = []          # in scope at/before start (or seeded)
    added_after_start: List[ReleaseScopeIssue] = []  # attached after the release started
    baseline_count: int = 0
    added_after_start_count: int = 0
    events: List[ReleaseEventResponse] = []


class ReleaseMilestoneResponse(BaseModel):
    """Minimal milestone schema for release responses."""
    id: uuid.UUID
    title: str
    state: str
    due_date: Optional[datetime] = None

    class Config:
        from_attributes = True


class ReleaseResponse(ReleaseBase):
    """Schema for release response."""
    id: uuid.UUID
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    state: ReleaseState
    released_at: Optional[datetime] = None
    owner_id: Optional[uuid.UUID] = None
    started_at: Optional[datetime] = None
    scope_locked: bool = False
    scope_locked_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    # Associated milestones
    milestones: List[ReleaseMilestoneResponse] = []

    # Computed fields
    issue_count_open: int = 0
    issue_count_closed: int = 0
    issue_count_total: int = 0
    progress_percentage: float = 0.0

    class Config:
        from_attributes = True


class ReleaseListResponse(BaseModel):
    """Schema for release list response."""
    releases: List[ReleaseResponse]
    total: int