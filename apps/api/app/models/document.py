"""Document models for document management with revision history."""

import enum

from sqlalchemy import Column, String, DateTime, Text, ForeignKey, Integer, JSON, Boolean, Float, UniqueConstraint, Enum
from sqlalchemy.dialects.postgresql import UUID, JSONB
from pgvector.sqlalchemy import Vector
from .ltree_type import LTREE

# Doc-chunk embedding dim — OpenAI text-embedding-3-small (matches CodeChunk.EMBEDDING_DIM).
DOC_EMBEDDING_DIM = 1536
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship, backref
import uuid

from ..core.database import Base


class ReviewStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"


class SpecReadiness(str, enum.Enum):
    """Human-owned spec readiness lifecycle (Spec Gate & Lock, F13).

    Gates whether an agent may begin work. Distinct from the agent-owned
    implementation lifecycle (SpecSection.status). See
    docs/spec-gate-and-lock-plan.md.
    """
    draft = "draft"                  # PM authoring
    in_review = "in_review"          # submitted; engineer reviewing
    needs_rework = "needs_rework"    # rejected / bounced back to PM
    agent_ready = "agent_ready"      # approved + locked/frozen; claimable by an agent
    in_progress = "in_progress"      # an agent has claimed and is working
    done = "done"                    # complete; ACs met with evidence


# Allowed readiness transitions: from_state -> set of reachable to_states.
# Enforced at the API layer (F13.4). Actors/gates are documented in the plan.
SPEC_READINESS_TRANSITIONS = {
    "draft": {"in_review"},
    "in_review": {"needs_rework", "agent_ready"},
    "needs_rework": {"draft"},
    "agent_ready": {"in_progress"},
    "in_progress": {"needs_rework", "done"},
    "done": {"in_progress"},  # reopen
}

# Readiness states in which a (locked) spec may be claimed: approved and nobody has started
# (agent_ready), or approved and another issue linked to the same spec has already started
# (in_progress). A spec shared by sibling subtasks moves to in_progress on the FIRST claim, so
# the claim gate must not treat that as "not approved" for the remaining siblings.
SPEC_CLAIMABLE_READINESS = frozenset({"agent_ready", "in_progress"})


class ContextType(str, enum.Enum):
    """Canonical taxonomy of agent context (context supply chain, Phase 0)."""
    durable_knowledge = "durable_knowledge"  # architecture, conventions, domain rules — slow-changing
    decision = "decision"                    # why we chose X — append-only, superseded not edited
    working_state = "working_state"          # current task progress, open questions — hot, TTL'd
    transcript = "transcript"                # raw session exhaust — excluded from default retrieval


class ContextStatus(str, enum.Enum):
    """Lifecycle status of a context unit. Units are never hard-deleted — they are
    superseded or deprecated so provenance and history survive."""
    active = "active"
    superseded = "superseded"
    deprecated = "deprecated"


class Folder(Base):
    """Folder model for organizing documents in a tree structure."""

    __tablename__ = "folders"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    # Legacy repo binding — nullable now that folders can live directly under a workspace
    # (docs decoupling, atlas #421/#422). Kept during the transition.
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )
    # Workspace-level folder home (project-independent). Set for new/migrated folders.
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )
    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("folders.id", ondelete="CASCADE"),
        nullable=True,  # null = root folder
        index=True
    )
    name = Column(
        String(255),
        nullable=False
    )
    path = Column(
        LTREE,
        nullable=False,
        index=True  # For fast subtree queries
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    repository = relationship("Repository", backref="folders")
    parent = relationship("Folder", remote_side=[id], backref="children")

    # Unique folder name within parent
    __table_args__ = (
        UniqueConstraint("parent_id", "name", name="uq_folder_parent_name"),
    )

    def __repr__(self) -> str:
        return f"<Folder(id={self.id}, name={self.name}, path={self.path})>"


class Document(Base):
    """Document model for managing document metadata."""

    __tablename__ = "documents"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    folder_id = Column(
        UUID(as_uuid=True),
        ForeignKey("folders.id", ondelete="CASCADE"),
        nullable=True,  # null = root of docs
        index=True
    )
    title = Column(
        String(255),
        nullable=False,
        index=True
    )
    current_revision_id = Column(
        UUID(as_uuid=True),
        # ForeignKey will be added after DocumentRevision is defined
        nullable=True,  # null until first revision is created
        index=True
    )
    # Working draft: a staged next version built via chat (/refine) that is NOT live until published.
    # current_revision_id stays the ACTIVE version readers/agents/KB see; draft_revision_id is the draft
    # head (null when there's no open draft). Publish promotes draft→current; discard drops it. Plain
    # UUID (like current_revision_id) — no FK/relationship, so no mapper ambiguity.
    draft_revision_id = Column(
        UUID(as_uuid=True),
        nullable=True,
        index=True,
    )
    author_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Multi-user collaboration mode (Phase 2+): 'async' (lock + revisions, the default) or 'live'
    # (real-time co-edit — Phase 1). Per-doc; the author chooses which mode to use.
    collaboration_mode = Column(
        String(10), nullable=False, default="async", server_default="async",
    )

    # Lock fields
    is_locked = Column(
        Boolean,
        default=False,
        nullable=False,
    )
    locked_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )
    locked_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )
    lock_reason = Column(
        String(500),
        nullable=True,
    )

    # Review workflow
    review_status = Column(
        String(20),
        nullable=True,  # "pending_review", "approved", "changes_requested", "partially_approved"
    )

    # ── Spec Gate & Lock (F13): human-owned readiness lifecycle ──
    # String-backed (values from SpecReadiness) for migration safety; validated at
    # the API layer. server_default lets an ALTER backfill existing rows to 'draft'.
    # Custom workspace stage (models/document_lifecycle.DocumentStage.key); None = the default stage for
    # the document's readiness phase.
    stage_key = Column(String(40), nullable=True)
    readiness = Column(
        String(32),
        nullable=False,
        server_default="draft",
        default="draft",
        index=True,
    )

    # ── Context supply chain (Phase 0): taxonomy + provenance ──
    context_type = Column(
        Enum(ContextType, name="context_type"),
        default=ContextType.durable_knowledge,
        nullable=False,
        index=True,
    )
    context_status = Column(
        Enum(ContextStatus, name="context_status"),
        default=ContextStatus.active,
        nullable=False,
        index=True,
    )
    # Self-reference: this document supersedes another (which gets context_status=superseded).
    supersedes_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    authored_by_type = Column(
        String(20),
        default="human",
        nullable=False,  # "human" or "agent" — denormalized from author for retrieval ranking
    )
    source_session_id = Column(
        String(128),
        nullable=True,
        index=True,  # which agent session produced this unit
    )
    derived_from = Column(
        JSON,
        nullable=True,  # provenance lineage: list of {"type": ..., "id": ..., "note": ...}
    )
    confidence = Column(
        Float,
        nullable=True,  # 0.0–1.0 author/agent confidence
    )
    verified_by_human = Column(
        Boolean,
        default=False,
        nullable=False,
    )
    verified_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )
    verified_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )
    expires_at = Column(
        DateTime(timezone=True),
        nullable=True,  # TTL — primarily for working_state
    )

    # ── Human-facing editorial classification (distinct from context_type) ──
    # What KIND of doc this is (Architecture, Product Spec, …). Per-workspace
    # configurable; see DocumentCategory. SET NULL so deleting a category keeps the doc.
    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("document_categories.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # What project context the writer grounded the last generation on (atlas #401): {specs, code,
    # issues} counts — powers the "Grounded on N specs · M code · K issues" chip.
    grounding = Column(JSONB, nullable=True)
    # Original uploaded source file (atlas #649): when a Document is created from an upload, the raw file
    # is kept in object_store and this records its provenance so we can re-parse or download it —
    # {blob_key, name, mime, size, status: parsing|ready|failed, parser, parsed_at, error}. Markdown is
    # the working copy (content_text); this is the source of truth. NULL for authored (non-uploaded) docs.
    source_file = Column(JSONB, nullable=True)

    # Product-scaffold provenance (atlas #663 follow-up): distinguish generated vs authored + regen
    # safely. scaffold_key = the template path (its presence == "generated by the scaffold");
    # scaffold_version = the template version that last wrote it; scaffold_hash = sha256 of the content
    # the scaffold last wrote. A user edit changes content_text but NOT scaffold_hash, so
    # sha256(current) != scaffold_hash ⟺ the user has authored over it → never overwrite on regen.
    scaffold_key = Column(String, nullable=True)
    scaffold_version = Column(String, nullable=True)
    scaffold_hash = Column(String, nullable=True)

    @property
    def scaffold_generated(self) -> bool:
        """True if this doc was seeded by the product scaffold (vs human-authored)."""
        return bool(self.scaffold_key)

    @property
    def scope(self) -> str:
        """'repo' for a repository's document, 'workspace' for a workspace-level one."""
        return "repo" if self.repository_id else "workspace"

    @property
    def parse_status(self):
        """Async-parse state for an uploaded doc (atlas #650): parsing|ready|failed, or None if authored
        (not from an upload). Surfaced on DocumentResponse so the library can badge in-flight/failed docs."""
        sf = self.source_file or {}
        return sf.get("status") or None

    @property
    def parse_error(self):
        return (self.source_file or {}).get("error") or None
    # ── Scan target (atlas #501): a GitHub repo the spec-writer VM clones + reads for GROUNDING,
    # independent of the owning project (repository_id). Lets a workspace-level (project-less) spec
    # attach a repo to scan without turning it into a project. NULL = nothing to scan (unless the doc
    # belongs to a project, whose repo is used). Resolved by spec_writer_sdk.resolve_scan_source.
    scan_github_url = Column(String(512), nullable=True)
    scan_github_owner = Column(String(512), nullable=True)
    scan_github_repo = Column(String(512), nullable=True)
    scan_github_branch = Column(String(512), nullable=True)
    # A LIST of repos to scan (atlas #502): [{owner, repo, github_url, branch}]. Supersedes the single
    # scan_github_* above (kept as legacy). A project-bound spec grounds on the project repo PLUS these.
    scan_repos = Column(JSONB, nullable=True)
    # HTML prototype rendered in the Builder Preview pane (atlas — /preview): a self-contained page an
    # agent generates from the spec, + which revision it was built from. Regenerated on each /preview.
    preview_html = Column(Text, nullable=True)              # latest-generated (default + back-compat)
    preview_revision_number = Column(Integer, nullable=True)  # which version the latest preview is of
    # Per-version prototypes: {revision_number(str) → html}, so /preview vN accumulates + is switchable.
    preview_html_by_rev = Column(JSONB, nullable=True)
    # Custom metadata field VALUES (DMS governance) — { field_key: value } keyed by the workspace's
    # DocumentFieldDefinition keys. Free-form JSONB so adding a field never needs a migration; the
    # definitions (label/type/options/required) live in document_field_definitions.
    properties = Column(JSONB, nullable=True)
    # SpecOps readiness (atlas #614): last LLM dimension assessment {dimensions:{k:{score,note}},
    # summary, assessed_at}. Objective signals (AC coverage / assumptions / open changes) are live.
    readiness_assessment = Column(JSONB, nullable=True)
    # ── Records management (DMS governance) ──
    # Legal hold: while True, the doc cannot be hard-deleted OR expire, regardless of retention —
    # for litigation/audit. Retention: must be kept until retention_until; deletion before then is
    # blocked (after it, the doc may be disposed). Hold overrides everything.
    legal_hold = Column(Boolean, nullable=False, server_default="false", default=False)
    legal_hold_reason = Column(Text, nullable=True)
    retention_until = Column(DateTime(timezone=True), nullable=True)
    retention_reason = Column(Text, nullable=True)
    # ── Routed sign-off (DMS governance approval workflow) ──
    # A doc can be routed to one or more human approvers who each formally sign off. When ALL
    # routed approvers approve, the doc is approved-of-record (signoff_status='approved') and
    # locked/frozen; any rejection flips it to 'rejected'. NULL = never routed. Distinct from the
    # spec gate (readiness→agent_ready, engineer-owned); sign-off applies to ANY document type.
    signoff_status = Column(String(20), nullable=True)  # None | "pending" | "approved" | "rejected"
    signed_off_at = Column(DateTime(timezone=True), nullable=True)
    # Orthogonal to category: this doc is a reusable template/skeleton, not real content.
    is_template = Column(
        Boolean,
        nullable=False,
        server_default="false",
        default=False,
        index=True,
    )

    # Relationships
    repository = relationship("Repository", backref="documents")
    workspace = relationship("Workspace", backref="documents")
    folder = relationship("Folder", backref="documents")
    author = relationship("User", backref="authored_documents", foreign_keys=[author_id])
    locked_by = relationship("User", foreign_keys=[locked_by_id])
    verified_by = relationship("User", foreign_keys=[verified_by_id])
    category = relationship("DocumentCategory", foreign_keys=[category_id])
    superseded_doc = relationship(
        "Document",
        remote_side=[id],
        foreign_keys=[supersedes_id],
        backref="superseded_by",
    )
    # current_revision will be added after DocumentRevision

    def __repr__(self) -> str:
        return f"<Document(id={self.id}, title={self.title})>"


class DocumentRevision(Base):
    """Document revision model for immutable version history."""

    __tablename__ = "document_revisions"

    # The snapshot this edit started from. Version numbers remain globally increasing
    # even when a writer branches from an older published snapshot.
    # GitHub mirror (models/document_lifecycle.GitHubDocMirror): the commit this version was mirrored in.
    git_commit_sha = Column(String(40), nullable=True)
    git_path = Column(String(500), nullable=True)
    git_synced_at = Column(DateTime(timezone=True), nullable=True)
    git_sync_error = Column(Text, nullable=True)
    base_revision_number = Column(Integer, nullable=True)

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    revision_number = Column(
        Integer,
        nullable=False,
        index=True
    )
    editor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True
    )
    title = Column(
        String(255),
        nullable=False  # Snapshot of title at this revision
    )
    content_json = Column(
        JSON,  # TipTap/ProseMirror JSON
        nullable=False
    )
    content_html = Column(
        Text,  # Rendered HTML for read-only views
        nullable=False
    )
    content_text = Column(
        Text,  # Plain text extract for search
        nullable=False
    )
    summary = Column(
        String(500),  # Optional edit message
        nullable=True
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    # Relationships
    document = relationship("Document", backref="revisions")
    editor = relationship("User", backref="document_edits")

    # Unique revision number per document
    __table_args__ = (
        UniqueConstraint("document_id", "revision_number", name="uq_document_revision_number"),
    )

    def __repr__(self) -> str:
        return f"<DocumentRevision(id={self.id}, document_id={self.document_id}, revision={self.revision_number})>"


class DocumentLockLog(Base):
    """Log of document lock/unlock actions."""

    __tablename__ = "document_lock_logs"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action = Column(
        String(10),
        nullable=False,
    )  # "locked" or "unlocked"
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
    )
    reason = Column(
        String(500),
        nullable=True,
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    document = relationship("Document", backref="lock_logs")
    user = relationship("User")

    def __repr__(self) -> str:
        return f"<DocumentLockLog(id={self.id}, action={self.action}, document_id={self.document_id})>"


class DocumentReview(Base):
    """Review submitted on a document by a reviewer."""

    __tablename__ = "document_reviews"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    reviewer_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    requested_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,  # nullable for rows created before this column existed
        index=True,
    )
    status = Column(
        Enum(ReviewStatus),
        default=ReviewStatus.PENDING,
        nullable=False,
    )
    body = Column(Text, nullable=True)  # Review comments in markdown
    revision_number = Column(Integer, nullable=True)  # Which revision was reviewed
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    document = relationship("Document", backref="reviews")
    reviewer = relationship("User", backref="document_reviews", foreign_keys=[reviewer_id])
    requested_by = relationship("User", foreign_keys=[requested_by_id])

    def __repr__(self) -> str:
        return f"<DocumentReview(id={self.id}, document_id={self.document_id}, status={self.status})>"


class DocumentComment(Base):
    """Comment on a document, optionally tied to a review and section."""

    __tablename__ = "document_comments"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    review_id = Column(
        UUID(as_uuid=True),
        ForeignKey("document_reviews.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    author_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    body = Column(Text, nullable=False)
    section_ref = Column(String(500), nullable=True)  # e.g. "Section 2: OAuth"
    # GitHub-style line-range anchor (atlas #254): 1-based inclusive line span of the revision
    # this comment pins to. Both null for doc/section-level comments.
    line_start = Column(Integer, nullable=True)
    line_end = Column(Integer, nullable=True)
    # Text-quote anchor (atlas #254 hardening): the verbatim text of the commented line span at
    # creation. Line numbers drift across revisions, so on render we re-locate the comment by
    # matching this quote in the current content (GitHub/#540 model) rather than trusting the raw
    # line numbers — and mark it "outdated" (showing this snapshot) when no match is found.
    anchor_text = Column(Text, nullable=True)
    resolved = Column(Boolean, default=False, nullable=False)
    # Who resolved it + when (atlas #447 follow-up) — powers "resolved by <name>" in the comments view.
    resolved_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    revision_number = Column(Integer, nullable=True)
    # Threading (collaborative PRD, atlas #599): a reply points at its parent comment; top-level
    # comments have none. CASCADE so deleting a thread root removes its replies.
    parent_comment_id = Column(
        UUID(as_uuid=True), ForeignKey("document_comments.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Set when the author rewrites the comment text; shown as "edited" next to the time.
    edited_at = Column(DateTime(timezone=True), nullable=True)

    # Batch review: a reviewer can collect comments ("Add to review") and send them together
    # ("Submit review"), like a GitHub PR review. Until then the comment is ``pending``: only its
    # author sees it, it notifies nobody and it does not block approval. Submitting clears
    # ``pending`` on all of the author's pending comments on the document and stamps them with one
    # ``batch_id``, so an agent can fetch the whole batch (ros MCP ``get_document_review``) and
    # apply it in one revision. NULL batch_id = a comment posted on its own.
    pending = Column(Boolean, nullable=False, default=False, server_default="false", index=True)
    batch_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    # When the batch was submitted (same for every comment in it). ``created_at`` is when the comment
    # was drafted, so batches are ordered — and waiting agents woken — by this instead.
    submitted_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships. Two FKs to users (author + resolver), so foreign_keys must be explicit.
    document = relationship("Document", backref="doc_comments")
    review = relationship("DocumentReview", backref="comments")
    author = relationship("User", foreign_keys=[author_id], backref="doc_comments_authored")
    resolver = relationship("User", foreign_keys=[resolved_by_id])

    def __repr__(self) -> str:
        return f"<DocumentComment(id={self.id}, document_id={self.document_id})>"


class DocumentCommentReaction(Base):
    """An emoji reaction on a document comment (collaborative PRD, atlas #599). One row per
    (comment, user, emoji) — toggling removes it."""

    __tablename__ = "document_comment_reactions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    comment_id = Column(
        UUID(as_uuid=True), ForeignKey("document_comments.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    emoji = Column(String(16), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("comment_id", "user_id", "emoji", name="uq_doc_comment_reaction"),)


SUGGESTION_STATUSES = ("pending", "accepted", "rejected")


class DocumentSuggestion(Base):
    """A proposed edit to a span of a document — track-changes for PRDs (collaborative PRD, atlas #600).

    A collaborator proposes replacing an anchored line span (``anchor_text``, the verbatim original)
    with ``proposed_text``. It stays ``pending`` until a HUMAN editor accepts it — which splices the
    replacement into the current revision and records ``applied_revision_number`` — or rejects it
    (accountability sits with humans). Anchored the same way as line comments (#254): a line span plus
    a verbatim quote so it re-locates across revisions, and is flagged outdated when the quote no
    longer matches the current content."""

    __tablename__ = "document_suggestions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    author_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    status = Column(String(12), nullable=False, default="pending", server_default="pending")
    # Anchor (mirrors DocumentComment #254): 1-based inclusive line span + verbatim quote of the
    # ORIGINAL text, taken against `revision_number`.
    line_start = Column(Integer, nullable=True)
    line_end = Column(Integer, nullable=True)
    anchor_text = Column(Text, nullable=True)      # verbatim original span — the durable locator
    proposed_text = Column(Text, nullable=False)   # the replacement text
    note = Column(Text, nullable=True)             # optional rationale for the change
    revision_number = Column(Integer, nullable=True)
    resolved_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    applied_revision_number = Column(Integer, nullable=True)  # revision created when accepted
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    # Two FKs to users (author + resolver) → explicit foreign_keys.
    document = relationship("Document", backref="suggestions")
    author = relationship("User", foreign_keys=[author_id])
    resolver = relationship("User", foreign_keys=[resolved_by_id])

    def __repr__(self) -> str:
        return f"<DocumentSuggestion(id={self.id}, document_id={self.document_id}, status={self.status})>"


# Annotation status: active (anchored) | stale (span not found at the current revision — needs
# re-anchor) | resolved (dismissed). See DOC_ANNOTATIONS_ENABLED + api/documents annotations.
ANNOTATION_STATUSES = ("active", "stale", "resolved")


class DocumentAnnotation(Base):
    """A highlighted SPAN of a document (atlas #540), the anchor a highlight-scoped issue points at.

    Complements the line-range DocumentComment (#254): this is a CHARACTER-level anchor stored
    OUT-OF-BAND (the editor round-trips markdown, not ProseMirror JSON, and the read-only spec view is
    rendered markdown — so an inline TipTap mark would neither serialize nor display). The anchor is
    two layers over ``content_text``: ``from_pos``/``to_pos`` are character offsets into the revision's
    ``content_text`` (the fast path), and ``quoted_text`` + ``prefix``/``suffix`` are the W3C
    text-quote fallback used to re-locate the span when the doc is edited (the robust path). Pinned to
    the ``revision_id`` it was made against, so it can be flagged ``stale`` when the doc moves on and
    the quote no longer resolves. The frontend renders the highlight as an overlay from these fields.

    An annotation may back zero or more issues (the link lives on ``issue_documents.annotation_id``),
    so it can also stand alone as a pure highlight/comment later (P3)."""

    __tablename__ = "document_annotations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True, index=True)
    # The revision this span was anchored against (staleness = document.current_revision_id moved on).
    revision_id = Column(
        UUID(as_uuid=True), ForeignKey("document_revisions.id", ondelete="SET NULL"), nullable=True)
    # Character offsets into the revision's content_text at creation — the fast path (re-verified
    # against quoted_text on read; the text-quote is the durable anchor if the doc was edited).
    from_pos = Column(Integer, nullable=False)
    to_pos = Column(Integer, nullable=False)
    # W3C text-quote anchor: the selected text + a short window of surrounding context to re-locate by.
    quoted_text = Column(Text, nullable=False)
    prefix = Column(String(200), nullable=True)
    suffix = Column(String(200), nullable=True)
    status = Column(String(20), nullable=False, default="active", server_default="active", index=True)
    created_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # passive_deletes → let the DB's ondelete=CASCADE remove annotations when a doc is deleted,
    # rather than the ORM trying to NULL the NOT-NULL document_id.
    document = relationship("Document", backref=backref("annotations", passive_deletes=True))
    created_by = relationship("User")

    def __repr__(self) -> str:
        return f"<DocumentAnnotation(id={self.id}, document_id={self.document_id}, status={self.status})>"


# ── Enhancements / change requests (atlas #110) ───────────────────────────────
# Statuses of a proposal against the master copy. It stays `open` until a human decides:
# accepting splices it into the master (one new revision), rejecting/withdrawing leaves the
# master untouched. Never deleted — the trail of what was asked for and refused is the point.
ENHANCEMENT_STATUSES = ("open", "accepted", "rejected", "withdrawn")


class DocumentEnhancement(Base):
    """A proposed change to a document, filed AGAINST the master copy instead of forking a version.

    A spec already versions (DocumentRevision). What it could not express was a *proposal*: someone
    asking for a specific change, with a reason, before the master moves. That is this row.

    The document itself stays the one true master (``documents.current_revision_id``) — an enhancement
    never forks it. What the enhancement carries is ``proposed_text``: markdown for the section(s) it
    wants the master to say. At create/update time the API classifies it against the master (see
    ``services.doc_enhancements.detect_impact``) and stores the verdict here:

      * ``kind='additive'``  — every section it proposes is new; the master gains text, loses none.
      * ``kind='modifying'`` — it rewrites (or removes) sections the master ALREADY has. This is the
        case the issue cares about: it is flagged, and the per-section before/after lives in ``impact``.

    ``impacted_keys`` is the flat list of section keys it touches — the join that lets the master copy
    render "this section came from E-3" (``master_provenance``). ``base_revision_number`` pins what the
    author was looking at, so a proposal that has since been overtaken can be flagged as drifted rather
    than silently overwriting someone else's edit.

    On accept the API applies the proposal to the master and records ``applied_revision_number`` — so
    every part of the master traces back to the enhancement that authored it."""

    __tablename__ = "document_enhancements"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    # Per-document sequential ref ('E-1', 'E-2', …) — the human handle used in review + in the master's
    # provenance links. Assigned once, never renumbered.
    number = Column(Integer, nullable=False)
    title = Column(String(255), nullable=False)
    # The "why" — rationale for the change request. Free text; never merged into the master.
    body = Column(Text, nullable=True)
    # The "what" — markdown of the section(s) the master should carry, as the author wrote it. Merged
    # into the master verbatim on accept (after heading normalization, see normalize_proposal).
    proposed_text = Column(Text, nullable=False, server_default="")
    # The existing master section this proposal targets, when the author picked one (a section key).
    # NULL = the proposal is self-describing (its own headings) or is a brand-new section.
    target_section_key = Column(String(255), nullable=True)
    # Section keys the author asks to DROP from the master. Always counts as 'modifying'.
    removed_sections = Column(JSONB, nullable=True)

    status = Column(String(16), nullable=False, default="open", server_default="open", index=True)
    # Detected verdict: additive | modifying | no_change. Recomputed whenever the proposal or the
    # master changes; persisted so lists can filter/badge without re-diffing every row.
    kind = Column(String(16), nullable=True, index=True)
    # Snapshot of the per-section diff at the last computation:
    # [{key, heading, level, status, master_excerpt, proposed_excerpt}].
    impact = Column(JSONB, nullable=True)
    # Flat list of the section keys this enhancement changes — the provenance join key.
    impacted_keys = Column(JSONB, nullable=True)

    # What the author was proposing against (drift detection) …
    base_revision_id = Column(
        UUID(as_uuid=True), ForeignKey("document_revisions.id", ondelete="SET NULL"), nullable=True)
    base_revision_number = Column(Integer, nullable=True)
    # … and the master revision that accepting it produced.
    applied_revision_id = Column(
        UUID(as_uuid=True), ForeignKey("document_revisions.id", ondelete="SET NULL"), nullable=True)
    applied_revision_number = Column(Integer, nullable=True)

    author_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    decided_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # passive_deletes → the DB's ondelete=CASCADE clears these when the document goes, rather than the
    # ORM trying to NULL the NOT-NULL document_id.
    document = relationship("Document", backref=backref("enhancements", passive_deletes=True))
    author = relationship("User", foreign_keys=[author_id])
    decided_by = relationship("User", foreign_keys=[decided_by_id])

    __table_args__ = (
        UniqueConstraint("document_id", "number", name="uq_document_enhancement_number"),
    )

    @property
    def ref(self) -> str:
        """Stable human reference ('E-4') — what the master's provenance links cite."""
        return f"E-{self.number}"

    def __repr__(self) -> str:
        return (f"<DocumentEnhancement(id={self.id}, document_id={self.document_id}, "
                f"ref={self.ref}, status={self.status}, kind={self.kind})>")

class ACCategory(str, enum.Enum):
    functional = "functional"
    performance = "performance"
    security = "security"
    ux = "ux"


class ACStatus(str, enum.Enum):
    not_met = "not_met"
    met = "met"
    waived = "waived"


class SpecSection(Base):
    """A section within a spec document, trackable for agent-driven development."""

    __tablename__ = "spec_sections"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    title = Column(
        String(500),
        nullable=False
    )
    content = Column(
        Text,
        nullable=False
    )
    position = Column(
        Integer,
        nullable=False,
        default=0  # order within document
    )
    status = Column(
        String(20),
        default="not_started",
        nullable=False  # not_started, in_progress, implemented, reviewed
    )
    assigned_agent = Column(
        String(100),
        nullable=True  # agent identifier
    )
    linked_issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="SET NULL"),
        nullable=True
    )
    linked_pr_url = Column(
        String(500),
        nullable=True
    )
    # Nesting (atlas #410): a subsection points at its parent section; level = heading depth
    # (2 = ##, 3 = ###, …). Top-level sections have parent_id NULL, level 2. Additive — existing
    # rows default to top-level, so flat consumers are unaffected.
    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("spec_sections.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    level = Column(
        Integer,
        nullable=False,
        server_default="2",
        default=2,
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now()
    )

    # Relationships
    document = relationship("Document", backref="sections")
    linked_issue = relationship("Issue", backref="spec_sections")
    acceptance_criteria = relationship(
        "AcceptanceCriterion",
        backref="section",
        cascade="all, delete-orphan",
        order_by="AcceptanceCriterion.position",
    )

    def __repr__(self) -> str:
        return f"<SpecSection(id={self.id}, title={self.title}, status={self.status})>"


class AcceptanceCriterion(Base):
    """A verifiable acceptance criterion attached to a spec section."""

    __tablename__ = "acceptance_criteria"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    section_id = Column(
        UUID(as_uuid=True),
        ForeignKey("spec_sections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Stable, per-document human ref ('AC-1', 'AC-2', ...). Assigned at creation,
    # NEVER renumbered on edit/reorder — tests bind to it (@verifies("AC-3")) and
    # the traceability/UI surfaces point at it. The UUID stays the canonical key.
    ref = Column(Text, nullable=True, index=True)
    description = Column(Text, nullable=False)
    category = Column(
        Enum(ACCategory, name="ac_category", create_type=True),
        default=ACCategory.functional,
        nullable=False,
    )
    status = Column(
        Enum(ACStatus, name="ac_status", create_type=True),
        default=ACStatus.not_met,
        nullable=False,
    )
    verified_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    evidence = Column(Text, nullable=True)  # PR URL, test log, CI link — required for met/waived
    # The check that last decided this criterion (docs/agent-loop-plan.md, step 3).
    verified_by_check_id = Column(UUID(as_uuid=True), ForeignKey("checks.id", ondelete="SET NULL", use_alter=True,
                                                                 name="acceptance_criteria_verified_by_check_id_fkey"), nullable=True)
    # How this criterion is verified (c6g.5, plan §5):
    #   "manual"                      — human-only, CI never touches it
    #   "automated:<test_identifier>" — auto-flips met/not_met from CI test results
    #   "automated:<metric_query>"    — reserved for metric-based verification
    # NULL is treated as "manual". The agent that extracts AC proposes the mapping;
    # a human ratifies it at approve_spec.
    verification_method = Column(Text, nullable=True)
    # AC-level implementing issue. Overrides the section's linked issue for THIS clause,
    # so one section's ACs can be attributed to different issues — a release can then
    # express "satisfies AC-5, AC-6 but not AC-7" precisely. NULL = inherit the section's
    # linked_issue_id (the common case; most sections map 1:1 to an issue).
    linked_issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    position = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # Relationships
    verifier = relationship("User", backref="verified_criteria")
    linked_issue = relationship("Issue", backref="linked_acceptance_criteria")

    def __repr__(self) -> str:
        return f"<AcceptanceCriterion(id={self.id}, status={self.status})>"


def next_ac_ref(db, document_id) -> str:
    """Next stable per-document acceptance-criterion ref ('AC-1', 'AC-2', ...).

    Numbered across every section of a document and computed from the max existing
    numeric suffix, so deletions never cause reuse/collision. Assigned once at
    creation and never renumbered — test tags (@verifies("AC-3")) and the
    traceability UI bind to it.
    """
    import re

    rows = (
        db.query(AcceptanceCriterion.ref)
        .join(SpecSection, AcceptanceCriterion.section_id == SpecSection.id)
        .filter(SpecSection.document_id == document_id)
        .all()
    )
    max_n = 0
    for (ref,) in rows:
        if not ref:
            continue
        m = re.match(r"AC-(\d+)$", ref.strip())
        if m:
            max_n = max(max_n, int(m.group(1)))
    return f"AC-{max_n + 1}"


SPEC_QUESTION_SOURCES = ("spec_writer", "spec_planner", "manual")
SPEC_QUESTION_STATUSES = ("open", "answered", "dismissed")
# §15 epistemic taxonomy (atlas #612) — WHAT KIND of gap an open question represents:
#   known          = we have the answer (or it's been answered);
#   inferred       = an agent proposed/assumed an answer, not yet human-confirmed;
#   unknown        = we genuinely don't have the answer yet;
#   needs_decision = a fork requiring a human scope/product decision (a blocker).
# Orthogonal to status: readiness treats unknown + needs_decision as gaps (needs_decision blocks).
SPEC_QUESTION_CLASSIFICATIONS = ("known", "inferred", "unknown", "needs_decision")


class SpecQuestion(Base):
    """A clarifying / open question about a spec, with its human answer.

    Captured from the drafting + planning agents — ``spec_writer``'s "Open questions" section
    and ``spec_planner``'s ``clarifying_questions`` — and persisted so a human can answer them in
    a UI and feed the answers back to refine the spec (ask → answer → refine). Answering is a
    human scope decision; the agents only ask. Deduped per document by question text.
    """

    __tablename__ = "spec_questions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ref = Column(String(16), nullable=True, index=True)          # 'Q-1', 'Q-2', … per document (atlas #612)
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=True)
    # open | answered | dismissed (SPEC_QUESTION_STATUSES) — validated at the API layer.
    status = Column(String(16), nullable=False, default="open", server_default="open")
    # known | inferred | unknown | needs_decision (SPEC_QUESTION_CLASSIFICATIONS, atlas #612) — the
    # §15 taxonomy. Feeds readiness (unknown + needs_decision = gaps) + the impact-graph feed.
    classification = Column(String(16), nullable=False, default="unknown", server_default="unknown")
    # spec_writer | spec_planner | manual (SPEC_QUESTION_SOURCES) — where the question came from.
    source = Column(String(20), nullable=False, default="manual", server_default="manual")
    # MCQ answer choices the drafting agent proposed (list[str]); [] = open-ended free text.
    # multi = the human may pick several (joined into ``answer``). Answering is the same either way.
    options = Column(JSON, nullable=False, default=list, server_default="[]")
    multi = Column(Boolean, nullable=False, default=False, server_default="false")
    answered_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    # Structured attribution for an answer relayed from OUTSIDE Atlas (e.g. a Slack reply reported by
    # the approvals agent, atlas #680): {"source": "slack", "id": "U123", "label": "Jane – Legal"}.
    # NULL for in-Atlas answers (answered_by_id holds the user then). Upgrade-safe: a signed direct
    # write from a Slack app could later populate this without the agent as intermediary.
    answered_by_external = Column(JSON, nullable=True)
    answered_at = Column(DateTime(timezone=True), nullable=True)
    # When a refine folded this answer into the spec + which revision it produced (atlas #263
    # follow-up). NULL = answered but not yet applied → the panel still offers "Refine spec".
    # A true record (immune to unrelated revisions), replacing the answered_at-vs-revision proxy.
    applied_at = Column(DateTime(timezone=True), nullable=True)
    applied_revision_id = Column(
        UUID(as_uuid=True), ForeignKey("document_revisions.id", ondelete="SET NULL"), nullable=True,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    document = relationship("Document", backref="spec_questions")
    answered_by = relationship("User")

    def __repr__(self) -> str:
        return f"<SpecQuestion(id={self.id}, ref={self.ref}, status={self.status})>"


def next_question_ref(db, document_id) -> str:
    """Next stable per-document open-question ref ('Q-1', 'Q-2', …, atlas #612).

    Computed from the max existing numeric suffix so dedup/dismiss never causes reuse. Assigned
    once at creation; dependency edges + the impact graph bind to it."""
    import re

    max_n = 0
    for (ref,) in db.query(SpecQuestion.ref).filter(SpecQuestion.document_id == document_id).all():
        if not ref:
            continue
        m = re.match(r"Q-(\d+)$", ref.strip())
        if m:
            max_n = max(max_n, int(m.group(1)))
    return f"Q-{max_n + 1}"


class DocumentVerification(Base):
    """An independent verifier's attestation that a context unit is correct.

    Multiple verifiers — human or agent — can each attest to the same document, and
    no verifier can override another's: each row is owned by its verifier. Only a
    HUMAN verification anchors the top retrieval-authority tier
    (Document.verified_by_human); agent verifications are recorded and visible but do
    not raise ranking — accountability sits with humans."""

    __tablename__ = "document_verifications"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "verifier_id",
            name="uq_document_verifications_document_id_verifier_id",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    verifier_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    verifier_type = Column(String(20), nullable=False, default="human")  # "human" | "agent"
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    document = relationship("Document", backref="verifications")
    verifier = relationship("User")

    def __repr__(self) -> str:
        return f"<DocumentVerification(doc={self.document_id}, verifier={self.verifier_id}, type={self.verifier_type})>"


class DocumentSignoff(Base):
    """One routed approver's formal sign-off on a document (DMS governance approval).

    A document is routed to one or more human approvers; each records an approve/reject
    decision with an optional note. When every routed approver has approved, the document
    becomes approved-of-record (Document.signoff_status='approved') and is locked/frozen; a
    single rejection flips the document to 'rejected'. One row per (document, approver) —
    re-routing to the same approver resets that row to pending. Accountability sits with
    humans, so only humans are routed as approvers."""

    __tablename__ = "document_signoffs"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "approver_id",
            name="uq_document_signoffs_document_id_approver_id",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    approver_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requested_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    status = Column(String(20), nullable=False, default="pending")  # pending | approved | rejected
    note = Column(Text, nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    document = relationship("Document", backref="signoffs")
    approver = relationship("User", foreign_keys=[approver_id])
    requested_by = relationship("User", foreign_keys=[requested_by_id])

    def __repr__(self) -> str:
        return f"<DocumentSignoff(doc={self.document_id}, approver={self.approver_id}, status={self.status})>"


class DocumentChunk(Base):
    """Retrieval-ready sub-unit of a document (context supply chain, Phase 1).

    Documents are split into small, single-topic chunks so the assembler can pack a
    token budget with the most relevant *pieces* rather than whole sprawling docs.
    Chunks are regenerated on every revision write and carry a cached token count so
    budget accounting at assembly time is fast."""

    __tablename__ = "document_chunks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision_id = Column(
        UUID(as_uuid=True),
        ForeignKey("document_revisions.id", ondelete="CASCADE"),
        nullable=True,
        index=True,  # which revision this chunk was derived from
    )
    chunk_index = Column(Integer, nullable=False, default=0)  # order within the document
    heading = Column(String(500), nullable=True)  # nearest section heading, if any
    content = Column(Text, nullable=False)
    token_count = Column(Integer, nullable=False, default=0)
    # pgvector semantic index (atlas #263 Phase 3) — NULL when no embed key; lexical retrieval still
    # works. Mirrors CodeChunk.embedding so context_assembly can do hybrid (cosine + term-overlap).
    embedding = Column(Vector(DOC_EMBEDDING_DIM), nullable=True)
    embedding_model = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    document = relationship("Document", backref="chunks")

    def __repr__(self) -> str:
        return f"<DocumentChunk(id={self.id}, document_id={self.document_id}, idx={self.chunk_index})>"


# Note: current_revision_id FK is already defined in Document class.
# The relationship is configured via backref on DocumentRevision.
