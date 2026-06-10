"""Document and Folder related Pydantic schemas."""

from datetime import datetime
from typing import Optional, List, Any
from pydantic import BaseModel, Field, model_validator
import uuid


# ── Folder schemas ──────────────────────────────────────────────────────────

class FolderCreate(BaseModel):
    """Schema for folder creation."""
    name: str = Field(..., min_length=1, max_length=255)
    parent_id: Optional[uuid.UUID] = None


class FolderUpdate(BaseModel):
    """Schema for folder updates."""
    name: Optional[str] = Field(None, min_length=1, max_length=255)


class FolderResponse(BaseModel):
    """Schema for folder response."""
    id: uuid.UUID
    repository_id: uuid.UUID
    parent_id: Optional[uuid.UUID] = None
    name: str
    path: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# ── Document Revision schemas ──────────────────────────────────────────────

class DocumentRevisionCreate(BaseModel):
    """Schema for creating a new document revision."""
    content_json: Any = Field(..., description="TipTap/ProseMirror JSON content")
    content_html: str = Field(..., min_length=1)
    content_text: str = Field(default="")
    summary: Optional[str] = Field(None, max_length=500)


class DocumentRevisionResponse(BaseModel):
    """Schema for document revision response."""
    id: uuid.UUID
    document_id: uuid.UUID
    revision_number: int
    editor_id: uuid.UUID
    title: str
    content_json: Any
    content_html: str
    content_text: str
    summary: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class DocumentRevisionSummaryResponse(BaseModel):
    """Lightweight revision info for history listings (no content)."""
    id: uuid.UUID
    document_id: uuid.UUID
    revision_number: int
    editor_id: uuid.UUID
    title: str
    summary: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ── Document schemas ───────────────────────────────────────────────────────

class DocumentCreate(BaseModel):
    """Schema for document creation (includes first revision body)."""
    title: str = Field(..., min_length=1, max_length=255)
    folder_id: Optional[uuid.UUID] = None
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    content_json: Any = Field(..., description="TipTap/ProseMirror JSON content")
    content_html: str = Field(..., min_length=1)
    content_text: str = Field(default="")
    summary: Optional[str] = Field(None, max_length=500)


class DocumentUpdate(BaseModel):
    """Schema for updating document metadata (title / folder)."""
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    folder_id: Optional[uuid.UUID] = None


class DocumentResponse(BaseModel):
    """Schema for document response."""
    id: uuid.UUID
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    folder_id: Optional[uuid.UUID] = None
    title: str
    author_id: uuid.UUID
    current_revision_id: Optional[uuid.UUID] = None
    is_locked: bool = False
    locked_by_username: Optional[str] = None
    locked_at: Optional[datetime] = None
    lock_reason: Optional[str] = None
    review_status: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

    @model_validator(mode="wrap")
    @classmethod
    def _populate_locked_by_username(cls, values, handler):
        # If coming from an ORM model, extract locked_by.username
        obj = handler(values)
        if hasattr(values, "locked_by") and values.locked_by is not None:
            obj.locked_by_username = values.locked_by.username
        return obj


class DocumentDetailResponse(DocumentResponse):
    """Schema for document response including current revision content."""
    current_revision: Optional[DocumentRevisionResponse] = None


class DocumentListResponse(BaseModel):
    """Schema for paginated document list."""
    documents: List[DocumentResponse]
    total: int


class DocumentRevertRequest(BaseModel):
    """Schema for reverting to a specific revision."""
    revision_number: int = Field(..., ge=1, description="Revision number to revert to")
    summary: Optional[str] = Field(None, max_length=500, description="Optional message for the revert")


class DocumentLockRequest(BaseModel):
    """Schema for locking a document."""
    reason: Optional[str] = Field(None, max_length=500)


class DocumentUnlockRequest(BaseModel):
    """Schema for unlocking a document."""
    reason: Optional[str] = Field(None, max_length=500)


# ── Document Review schemas ──────────────────────────────────────────────


class DocumentReviewCreate(BaseModel):
    """Schema for creating/submitting a document review."""
    reviewer_id: Optional[uuid.UUID] = None  # If None, current user reviews
    issue_id: Optional[uuid.UUID] = None
    body: Optional[str] = None
    status: str = "pending"  # pending, approved, changes_requested
    revision_number: Optional[int] = None


class DocumentReviewUpdate(BaseModel):
    """Schema for updating a document review."""
    status: Optional[str] = None
    body: Optional[str] = None


class DocumentReviewResponse(BaseModel):
    """Schema for document review response."""
    id: uuid.UUID
    document_id: uuid.UUID
    issue_id: Optional[uuid.UUID] = None
    reviewer_id: uuid.UUID
    reviewer_username: Optional[str] = None
    status: str
    body: Optional[str] = None
    revision_number: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    comments: List[dict] = []

    class Config:
        from_attributes = True


class DocumentCommentCreate(BaseModel):
    """Schema for creating a comment on a document."""
    body: str = Field(..., min_length=1)
    section_ref: Optional[str] = None
    review_id: Optional[uuid.UUID] = None
    revision_number: Optional[int] = None


class DocumentCommentResponse(BaseModel):
    """Schema for document comment response."""
    id: uuid.UUID
    document_id: uuid.UUID
    review_id: Optional[uuid.UUID] = None
    author_id: uuid.UUID
    author_username: Optional[str] = None
    body: str
    section_ref: Optional[str] = None
    resolved: bool = False
    revision_number: Optional[int] = None
    created_at: datetime

    class Config:
        from_attributes = True


class RequestReviewInput(BaseModel):
    """Schema for requesting reviews from specific users."""
    reviewer_usernames: List[str] = []
    issue_id: Optional[uuid.UUID] = None
    message: Optional[str] = None


# ── Spec Section schemas ──────────────────────────────────────────────


class SpecSectionCreate(BaseModel):
    """Schema for creating a spec section."""
    title: str = Field(..., min_length=1)
    content: str = ""
    position: int = 0
    assigned_agent: Optional[str] = None


class SpecSectionUpdate(BaseModel):
    """Schema for updating a spec section."""
    title: Optional[str] = None
    content: Optional[str] = None
    status: Optional[str] = None  # not_started, in_progress, implemented, reviewed
    assigned_agent: Optional[str] = None
    linked_issue_id: Optional[uuid.UUID] = None
    linked_pr_url: Optional[str] = None
    position: Optional[int] = None


class SpecSectionResponse(BaseModel):
    """Schema for spec section response."""
    id: uuid.UUID
    document_id: uuid.UUID
    title: str
    content: str
    position: int
    status: str
    assigned_agent: Optional[str] = None
    linked_issue_id: Optional[uuid.UUID] = None
    linked_pr_url: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    feedback: List[dict] = []  # populated from document_comments matching this section
    acceptance_criteria: List["AcceptanceCriterionResponse"] = []

    class Config:
        from_attributes = True


# ── Acceptance Criteria schemas ──────────────────────────────────────


class AcceptanceCriterionCreate(BaseModel):
    """Schema for creating an acceptance criterion."""
    description: str = Field(..., min_length=1)
    category: str = "functional"  # functional, performance, security, ux
    position: int = 0


class AcceptanceCriterionUpdate(BaseModel):
    """Schema for updating an acceptance criterion."""
    description: Optional[str] = None
    category: Optional[str] = None
    position: Optional[int] = None


class AcceptanceCriterionSetStatus(BaseModel):
    """Schema for setting AC status with required evidence for met/waived."""
    status: str = Field(..., description="One of: not_met, met, waived")
    evidence: Optional[str] = Field(None, description="PR URL, test log, CI link — required for met/waived")

    @model_validator(mode="after")
    def evidence_required_for_met(self):
        if self.status in ("met", "waived") and not self.evidence:
            raise ValueError(f"Evidence is required when setting status to '{self.status}'")
        return self


class AcceptanceCriterionResponse(BaseModel):
    """Schema for acceptance criterion response."""
    id: uuid.UUID
    section_id: uuid.UUID
    description: str
    category: str
    status: str
    verified_by: Optional[uuid.UUID] = None
    evidence: Optional[str] = None
    position: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True
