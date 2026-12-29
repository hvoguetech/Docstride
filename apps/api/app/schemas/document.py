"""Document and Folder related Pydantic schemas."""

from datetime import datetime
from typing import Optional, List, Any, Literal
from pydantic import BaseModel, Field, model_validator, field_validator
import uuid


# ── Folder schemas ──────────────────────────────────────────────────────────

class FolderCreate(BaseModel):
    """Schema for folder creation."""
    name: str = Field(..., min_length=1, max_length=255)
    parent_id: Optional[uuid.UUID] = None


class FolderUpdate(BaseModel):
    """Schema for folder updates — rename (name) and/or reparent (parent_id)."""
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    # Reparent: a UUID moves the folder under that folder; an explicit null moves it to the root.
    # Omit the field entirely to leave placement unchanged — endpoints use exclude_unset to tell
    # "move to root" (present + null) apart from "don't move" (absent).
    parent_id: Optional[uuid.UUID] = None


class FolderResponse(BaseModel):
    """Schema for folder response."""
    id: uuid.UUID
    # repository_id is nullable now that folders can live directly under a workspace,
    # independent of any project (docs decoupling, atlas #421/#423).
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    parent_id: Optional[uuid.UUID] = None
    name: str
    path: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# ── Document Revision schemas ──────────────────────────────────────────────

class DocumentRevisionCreate(BaseModel):
    """Schema for creating a new document revision. Send either full content (content_json/html/text)
    OR a section-scoped splice (section_title + section_content) — the server splices that section into
    the current revision (atlas — Spec Agent §3), so content_* may be omitted in that case."""
    content_json: Any = Field(default=None, description="TipTap/ProseMirror JSON content")
    content_html: str = Field(default="")
    content_text: str = Field(default="")
    summary: Optional[str] = Field(None, max_length=500)
    section_title: Optional[str] = Field(None, description="Section-scoped apply: which section to splice")
    section_content: Optional[str] = Field(None, description="Section-scoped apply: the section's new markdown (incl. heading)")
    base_revision_number: Optional[int] = Field(None, ge=0)
    draft: bool = Field(False, description="Stage into the working DRAFT (the draft head), leaving the "
                        "live/current version untouched until published — instead of going live now.")


class DocumentRevisionResponse(BaseModel):
    """Schema for document revision response."""
    id: uuid.UUID
    document_id: uuid.UUID
    revision_number: int
    base_revision_number: Optional[int] = None
    editor_id: uuid.UUID
    # Denormalized author of this revision — so the History view shows a name ("who changed it"),
    # not the raw editor_id UUID. Populated from the `editor` relationship when present.
    editor_username: Optional[str] = None
    title: str
    content_json: Any
    content_html: str
    content_text: str
    summary: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True

    @model_validator(mode="wrap")
    @classmethod
    def _populate_editor_username(cls, values, handler):
        obj = handler(values)
        if hasattr(values, "editor") and values.editor is not None:
            obj.editor_username = values.editor.username
        return obj


class DocumentRevisionSummaryResponse(BaseModel):
    """Lightweight revision info for history listings (no content)."""
    id: uuid.UUID
    document_id: uuid.UUID
    revision_number: int
    base_revision_number: Optional[int] = None
    editor_id: uuid.UUID
    # Denormalized author of this revision (see DocumentRevisionResponse.editor_username) — the
    # History timeline labels each version with the person who made it, not a UUID.
    editor_username: Optional[str] = None
    title: str
    summary: Optional[str] = None
    created_at: datetime
    is_live: bool = False    # this revision is the live/current (active) version
    is_draft: bool = False   # this revision is the open working draft (staged, not yet published)
    # Version labels pointing at this revision (each label sits on at most one version of a doc).
    labels: list[dict] = []
    # GitHub mirror: the commit this version was mirrored in (when the workspace mirrors docs).
    git_commit_sha: Optional[str] = None
    git_commit_url: Optional[str] = None
    git_sync_error: Optional[str] = None

    class Config:
        from_attributes = True

    @model_validator(mode="wrap")
    @classmethod
    def _populate_editor_username(cls, values, handler):
        obj = handler(values)
        if hasattr(values, "editor") and values.editor is not None:
            obj.editor_username = values.editor.username
        return obj


# ── Document schemas ───────────────────────────────────────────────────────

class DocumentCreate(BaseModel):
    """Schema for document creation (includes first revision body)."""
    title: str = Field(..., min_length=1, max_length=255)
    folder_id: Optional[uuid.UUID] = None
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    content_json: Any = Field(default_factory=lambda: {"type": "doc", "content": []}, description="TipTap/ProseMirror JSON content")
    content_html: str = Field(default="", description="Rendered HTML (empty for a blank doc)")
    content_text: str = Field(default="")
    summary: Optional[str] = Field(None, max_length=500)
    # Context supply chain (Phase 0): taxonomy + provenance. Omit to inherit the category's
    # default_context_type (or durable_knowledge when uncategorized).
    context_type: Optional[str] = Field(None, description="durable_knowledge | decision | working_state | transcript")
    source_session_id: Optional[str] = Field(None, max_length=128)
    derived_from: Optional[Any] = Field(None, description="Provenance lineage: list of {type,id,note}")
    confidence: Optional[float] = Field(None, ge=0.0, le=1.0)
    expires_at: Optional[datetime] = Field(None, description="TTL override; defaults per type")
    supersedes_id: Optional[uuid.UUID] = Field(None, description="Doc this one supersedes (marked superseded)")
    scope: str = Field("repo", description="repo (default) | workspace — workspace shares this doc across the workspace")
    # Human-facing editorial classification (distinct from context_type). Accept either a
    # category slug/name (resolved against the repo's available categories) or an explicit id.
    category: Optional[str] = Field(None, description="Category slug or name, e.g. 'architecture' / 'Product Spec'")
    category_id: Optional[uuid.UUID] = Field(None, description="Explicit category id (overrides 'category')")
    is_template: bool = Field(False, description="This doc is a reusable template/skeleton, not real content")


class DocumentUpdate(BaseModel):
    """Schema for updating document metadata (title / folder / context type)."""
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    folder_id: Optional[uuid.UUID] = None
    context_type: Optional[str] = Field(None, description="durable_knowledge | decision | working_state | transcript")
    confidence: Optional[float] = Field(None, ge=0.0, le=1.0)
    expires_at: Optional[datetime] = None
    category: Optional[str] = Field(None, description="Category slug or name (resolved); empty string clears it")
    category_id: Optional[uuid.UUID] = Field(None, description="Explicit category id (overrides 'category')")
    is_template: Optional[bool] = None
    collaboration_mode: Optional[str] = Field(None, description="'async' | 'live'")


class DocumentSupersedeRequest(BaseModel):
    """Mark another document as superseded by this one."""
    superseded_id: uuid.UUID = Field(..., description="The document being superseded")
    reason: Optional[str] = Field(None, max_length=500)


class DocumentDeprecateRequest(BaseModel):
    """Mark a document as deprecated (kept for history, excluded from retrieval)."""
    reason: Optional[str] = Field(None, max_length=500)


class DocumentScopeRequest(BaseModel):
    """Promote a document to workspace scope, or demote back to repo scope."""
    scope: str = Field(..., description="repo | workspace")


class DocumentTransferRequest(BaseModel):
    """Reassign a document's author (ownership) to another workspace member."""
    new_author: str = Field(..., description="target user id (UUID) or username")


class DocumentResponse(BaseModel):
    """Schema for document response."""
    id: uuid.UUID
    repository_id: Optional[uuid.UUID] = None
    workspace_id: Optional[uuid.UUID] = None
    # "repo" (belongs to a repository) | "workspace" (workspace-level document).
    scope: Optional[str] = None
    folder_id: Optional[uuid.UUID] = None
    title: str
    author_id: uuid.UUID
    current_revision_id: Optional[uuid.UUID] = None
    is_locked: bool = False
    collaboration_mode: str = "async"   # 'async' (lock+revisions) | 'live' (real-time co-edit)
    locked_by_username: Optional[str] = None
    locked_at: Optional[datetime] = None
    lock_reason: Optional[str] = None
    review_status: Optional[str] = None
    # Spec Gate & Lock (F13): human-owned readiness lifecycle
    readiness: str = "draft"
    # Context supply chain (Phase 0): taxonomy + provenance
    context_type: str = "durable_knowledge"
    context_status: str = "active"
    authored_by_type: str = "human"
    source_session_id: Optional[str] = None
    derived_from: Optional[Any] = None
    confidence: Optional[float] = None
    verified_by_human: bool = False
    verified_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    supersedes_id: Optional[uuid.UUID] = None
    # Human-facing editorial classification (distinct from context_type)
    category_id: Optional[uuid.UUID] = None
    category_slug: Optional[str] = None
    category_name: Optional[str] = None
    is_template: bool = False
    # Effective lifecycle stage {key, name, color, phase, readiness} (workspace-defined stages).
    stage: Optional[dict] = None
    # Product-scaffold provenance (atlas #663 follow-up): True if this doc was generated by the product
    # scaffold (vs human-authored). Powers the "Generated" badge; safe-regen never overwrites edited ones.
    scaffold_generated: bool = False
    # What project context the writer grounded the last generation on (atlas #401): {specs, code, issues}.
    grounding: Optional[dict] = None
    # Async ingestion state for an uploaded doc (atlas #650): parsing|ready|failed (None if authored).
    parse_status: Optional[str] = None
    parse_error: Optional[str] = None
    # Custom metadata values (DMS governance): { field_key: value }.
    properties: Optional[dict] = None
    # Records management (DMS governance)
    legal_hold: bool = False
    legal_hold_reason: Optional[str] = None
    retention_until: Optional[datetime] = None
    retention_reason: Optional[str] = None
    # Routed sign-off (DMS governance approval workflow)
    signoff_status: Optional[str] = None  # None | "pending" | "approved" | "rejected"
    signed_off_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

    @field_validator("context_type", "context_status", mode="before")
    @classmethod
    def _enum_to_value(cls, v):
        return v.value if hasattr(v, "value") else v

    @model_validator(mode="wrap")
    @classmethod
    def _populate_locked_by_username(cls, values, handler):
        # If coming from an ORM model, extract locked_by.username + denormalize category.
        obj = handler(values)
        if hasattr(values, "locked_by") and values.locked_by is not None:
            obj.locked_by_username = values.locked_by.username
        if hasattr(values, "category") and values.category is not None:
            obj.category_slug = values.category.slug
            obj.category_name = values.category.name
        return obj


class IssueLinkedDocument(DocumentResponse):
    """A document linked to an issue + link-lifecycle governance (atlas #355). Extends
    DocumentResponse (additive fields, so existing consumers are unaffected)."""
    is_primary: bool = False
    # True when the primary doc has been revised since it was made primary (link-level staleness).
    spec_is_stale: bool = False
    # Version pin: the revision this link refers to (stamped when linked, re-pinnable). None = an
    # older unpinned link, which follows the latest version.
    linked_revision_id: Optional[uuid.UUID] = None
    linked_revision_number: Optional[int] = None
    current_revision_number: Optional[int] = None
    # True when the document has a newer published version than the pinned one (any link, not just primary).
    link_is_stale: bool = False


class PrimarySpecResult(BaseModel):
    """Result of designating an issue's primary spec (atlas #355): confirmation + the re-evaluated
    acceptance-criteria snapshot so the caller sees the close-gate impact immediately."""
    issue_number: int
    document_id: uuid.UUID
    is_primary: bool = True
    spec_is_stale: bool = False
    linked_revision_id: Optional[uuid.UUID] = None
    current_revision_id: Optional[uuid.UUID] = None
    readiness: str = "draft"
    is_locked: bool = False
    acceptance_total: int = 0
    acceptance_met: int = 0
    acceptance_not_met: int = 0


class DocumentDetailResponse(DocumentResponse):
    """Schema for document response including current revision content."""
    current_revision: Optional[DocumentRevisionResponse] = None
    # Open working draft (staged next version, not yet live) — null when there's no draft. The matching
    # entry in `revisions` carries is_draft=True; publish promotes it to current, discard drops it.
    draft_revision_id: Optional[uuid.UUID] = None
    # The open draft's full content, so a reader (e.g. the Builder Spec tab for a repo-less spec) can
    # render the staged next version without a second fetch. Null when there's no draft.
    draft_revision: Optional[DocumentRevisionResponse] = None
    # Real revision history (newest first), so the UI surfaces authored revisions
    # instead of mock data. Content is omitted here — fetch a specific revision for it.
    revisions: List[DocumentRevisionSummaryResponse] = []
    # Repo coordinates for repo-bound docs (null for repo-less workspace specs). Lets workspace-scoped
    # UIs reuse the repo-keyed doc actions (share/plan/coverage/release/readiness/comments/…) by
    # calling /repos/{owner}/{repo}/documents/{id}/… without a second lookup (atlas #449).
    owner: Optional[str] = None
    repo: Optional[str] = None
    # Workspace slug (for custom-metadata field definitions, which are workspace-scoped). Null when
    # the doc belongs to no workspace.
    workspace_slug: Optional[str] = None


class DocumentListResponse(BaseModel):
    """Schema for paginated document list."""
    documents: List[DocumentResponse]
    total: int


class DocumentReviewerRef(BaseModel):
    """A reviewer on a document + their review state (for the Documents listing filters)."""
    username: str
    status: str   # ReviewStatus: pending | approved | changes_requested


class DocumentListingRow(BaseModel):
    """One row of the enriched workspace Documents listing (Ramanaos Redesign).

    Denormalized for the browse UI: owner, product, comment count, reviewers and a single
    derived `status` are joined in server-side so the table/cards render without N+1 fetches.
    Kept separate from DocumentResponse so the shared doc schema (and its many consumers)
    stays untouched."""
    id: uuid.UUID
    title: str
    updated_at: datetime
    # Derived display status: draft | in_review | approved | indexed
    status: str
    # The document's lifecycle stage {key, name, color, phase, readiness} (workspace-defined stages).
    stage: Optional[dict] = None
    category_name: Optional[str] = None
    category_slug: Optional[str] = None
    owner_username: Optional[str] = None
    owner_avatar_url: Optional[str] = None
    comment_count: int = 0
    reviewers: List[DocumentReviewerRef] = []
    # Async-parse state for an UPLOADED doc (parsing|ready|failed), or None for an AUTHORED doc. Lets
    # the browse UI tell an authored spec from uploaded knowledge (atlas #654 — product Specs list only
    # authored docs; uploaded reference is the read-only Knowledge base).
    parse_status: Optional[str] = None
    # Spec progress, for the PRD views (dashboard): where it is, what's open, what's been built from it.
    readiness: Optional[str] = None        # draft | in_review | needs_rework | agent_ready | in_progress | done
    open_threads: int = 0                  # unresolved top-level comments on the current version
    draft_by: Optional[str] = None         # who proposed the revision waiting to be published (an agent, often)
    issues_total: int = 0                  # issues linked to it
    issues_closed: int = 0
    acs_total: int = 0                     # its acceptance criteria
    acs_met: int = 0                       # met or waived
    waiting_on_me: bool = False            # my review is requested on it


class DocumentListingResponse(BaseModel):
    """Enriched Documents listing + counts for the header ("N documents · M waiting on your review")."""
    documents: List[DocumentListingRow]
    total: int
    waiting_on_me: int = 0


class DocumentRevertRequest(BaseModel):
    """Schema for reverting to a specific revision."""
    revision_number: int = Field(..., ge=1, description="Revision number to revert to")
    summary: Optional[str] = Field(None, max_length=500, description="Optional message for the revert")


class DocumentLockRequest(BaseModel):
    """Schema for locking a document."""
    reason: Optional[str] = Field(None, max_length=500)


class LegalHoldRequest(BaseModel):
    """Place or release a legal hold (DMS governance). ``on=False`` releases it."""
    on: bool = True
    reason: Optional[str] = Field(None, max_length=500)


class RetentionRequest(BaseModel):
    """Set/clear a retention date (DMS governance). ``retention_until=None`` clears retention."""
    retention_until: Optional[datetime] = None
    reason: Optional[str] = Field(None, max_length=500)


# ── Routed sign-off schemas (DMS governance approval workflow) ───────────────

class SignoffRequestInput(BaseModel):
    """Route a document to one or more human approvers for formal sign-off."""
    approver_usernames: List[str] = Field(..., min_length=1)
    note: Optional[str] = Field(None, max_length=2000)


class SignoffDecisionInput(BaseModel):
    """A routed approver's decision on a document."""
    decision: Literal["approved", "rejected"]
    note: Optional[str] = Field(None, max_length=2000)


class DocumentSignoffResponse(BaseModel):
    """One routed approver's sign-off row."""
    id: uuid.UUID
    approver_id: uuid.UUID
    approver_username: Optional[str] = None
    status: str
    note: Optional[str] = None
    decided_at: Optional[datetime] = None
    requested_by_id: Optional[uuid.UUID] = None
    created_at: datetime

    class Config:
        from_attributes = True

    @model_validator(mode="wrap")
    @classmethod
    def _populate_approver_username(cls, values, handler):
        obj = handler(values)
        if hasattr(values, "approver") and values.approver is not None:
            obj.approver_username = values.approver.username
        return obj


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
    # GitHub-style line-range anchor (1-based inclusive), against `revision_number` (#254).
    line_start: Optional[int] = Field(None, ge=1)
    line_end: Optional[int] = Field(None, ge=1)
    # Verbatim text of the commented line span — the durable, revision-proof anchor (#254 hardening).
    anchor_text: Optional[str] = None
    review_id: Optional[uuid.UUID] = None
    revision_number: Optional[int] = None
    parent_comment_id: Optional[uuid.UUID] = None   # set → this comment is a reply (atlas #599)
    attachment_ids: List[uuid.UUID] = []  # uploaded attachments to link to this comment
    # Batch review: hold the comment as a private draft until the author submits the review
    # (POST …/comments/submit-review). Pending comments notify nobody and don't block approval.
    pending: bool = False


class DocumentReviewBatchSubmit(BaseModel):
    """Submit the caller's pending comments on a document as one review."""
    summary: Optional[str] = None          # overall note, posted as a document-level comment
    revision_number: Optional[int] = None  # the version the summary is about (defaults to current)


class DocumentCommentUpdate(BaseModel):
    """Schema for the author rewriting their own comment's text."""
    body: str = Field(..., min_length=1)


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


class DocumentSuggestionCreate(BaseModel):
    """Schema for proposing a track-changes edit to a document span (atlas #600)."""
    proposed_text: str  # the replacement (may be empty to propose a deletion)
    # Anchor of the ORIGINAL span, same model as line comments (#254): 1-based inclusive line span +
    # the verbatim quote so it re-locates across revisions, against `revision_number`.
    line_start: Optional[int] = Field(None, ge=1)
    line_end: Optional[int] = Field(None, ge=1)
    anchor_text: Optional[str] = None
    note: Optional[str] = None
    revision_number: Optional[int] = None


class RequestReviewInput(BaseModel):
    """Schema for requesting reviews from specific users."""
    reviewer_usernames: List[str] = []
    issue_id: Optional[uuid.UUID] = None
    message: Optional[str] = None


# ── Spec Section schemas ──────────────────────────────────────────────


# ── Custom document metadata (DMS governance) ──────────────────────────


class DocumentFieldDefinitionCreate(BaseModel):
    """Define a custom metadata field for a workspace (optionally scoped to one document type)."""
    key: str = Field(..., min_length=1, max_length=80, description="Value key stored on the doc")
    label: str = Field(..., min_length=1, max_length=200)
    field_type: str = Field("text", description="text | number | date | select | boolean")
    options: Optional[List[str]] = None            # for select
    required: bool = False
    category_slug: Optional[str] = None            # None = all document types
    sort_order: int = 0


class DocumentFieldDefinitionResponse(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    category_slug: Optional[str] = None
    key: str
    label: str
    field_type: str
    options: Optional[List[str]] = None
    required: bool
    sort_order: int

    class Config:
        from_attributes = True


class DocumentPropertiesUpdate(BaseModel):
    """Set custom metadata VALUES on a document. Merged into Document.properties by key; a null
    value clears that key."""
    properties: dict = Field(default_factory=dict)


class SpecSectionCreate(BaseModel):
    """Schema for creating a spec section."""
    title: str = Field(..., min_length=1)
    content: str = ""
    position: int = 0
    assigned_agent: Optional[str] = None


class ADRSectionCreate(BaseModel):
    """Add an inline Architecture Decision Record section. Only the title is required; the ADR
    fields default to blank placeholders (Status defaults to 'Proposed'). Server auto-numbers."""
    title: str = Field(..., min_length=1, max_length=200)
    status: Optional[str] = None
    context: Optional[str] = None
    decision: Optional[str] = None
    consequences: Optional[str] = None
    alternatives: Optional[str] = None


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


def _validate_verification_method(value):
    """Allow NULL/'manual' or 'automated:<ref>' (c6g.5, plan §5)."""
    if value is None or value == "manual":
        return value
    if not value.startswith("automated:") or len(value) <= len("automated:"):
        raise ValueError("verification_method must be 'manual' or 'automated:<test_ref>'")
    return value


class AcceptanceCriterionCreate(BaseModel):
    """Schema for creating an acceptance criterion."""
    description: str = Field(..., min_length=1)
    category: str = "functional"  # functional, performance, security, ux
    position: int = 0
    verification_method: Optional[str] = None

    _v_vm = field_validator("verification_method")(_validate_verification_method)


class AcceptanceCriterionUpdate(BaseModel):
    """Schema for updating an acceptance criterion."""
    description: Optional[str] = None
    category: Optional[str] = None
    position: Optional[int] = None
    verification_method: Optional[str] = None

    _v_vm = field_validator("verification_method")(_validate_verification_method)


class AcceptanceCriterionSetStatus(BaseModel):
    """Schema for setting AC status with required evidence for met/waived."""
    status: str = Field(..., description="One of: not_met, met, waived")
    evidence: Optional[str] = Field(None, description="PR URL, test log, CI link — required for met/waived")

    @model_validator(mode="after")
    def evidence_required_for_met(self):
        if self.status in ("met", "waived") and not self.evidence:
            raise ValueError(f"Evidence is required when setting status to '{self.status}'")
        return self


class AcceptanceCriterionLinkIssue(BaseModel):
    """Attribute a single AC to a specific implementing issue (overrides the section's
    linked issue). ``issue_id=None`` clears the override → the AC inherits its section."""
    issue_id: Optional[uuid.UUID] = None


class ACAttributionApply(BaseModel):
    """Apply evidence-derived AC→issue attribution proposals. ``ac_ids=None`` applies all
    current proposals; the server recomputes and picks the target issue (not the client)."""
    ac_ids: Optional[List[str]] = None


class AcceptanceCriterionResponse(BaseModel):
    """Schema for acceptance criterion response."""
    id: uuid.UUID
    section_id: uuid.UUID
    ref: Optional[str] = None  # stable per-document ref, e.g. "AC-3"
    description: str
    category: str
    status: str
    verified_by: Optional[uuid.UUID] = None
    evidence: Optional[str] = None
    verification_method: Optional[str] = None
    # AC-level implementing issue (overrides the section's). NULL = inherit the section.
    linked_issue_id: Optional[uuid.UUID] = None
    position: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class TestCaseSpecResponse(BaseModel):
    """A specified, not-yet-implemented check extracted from a spec (plan §9)."""
    id: uuid.UUID
    document_id: uuid.UUID
    section_id: Optional[uuid.UUID] = None
    repository_id: uuid.UUID
    title: str
    steps: Optional[str] = None
    category: str
    source_span: Optional[str] = None
    acceptance_criterion_id: Optional[uuid.UUID] = None
    bound_test_identifier: Optional[str] = None
    status: str
    authored_by_type: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class TestCaseSpecStatusUpdate(BaseModel):
    """Human-owned transition for an extracted test-case spec (plan §9)."""
    status: str = Field(..., description="proposed | confirmed | rejected")
    bound_test_identifier: Optional[str] = None

    @field_validator("status")
    @classmethod
    def _v_status(cls, v: str):
        if v not in ("proposed", "confirmed", "rejected"):
            raise ValueError("status must be proposed | confirmed | rejected")
        return v


class DocumentVerificationResponse(BaseModel):
    """One verifier's attestation on a document (human or agent)."""
    id: uuid.UUID
    document_id: uuid.UUID
    verifier_id: uuid.UUID
    verifier_type: str
    created_at: datetime

    class Config:
        from_attributes = True
