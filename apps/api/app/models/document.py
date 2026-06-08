"""Document models for document management with revision history."""

import enum

from sqlalchemy import Column, String, DateTime, Text, ForeignKey, Integer, JSON, Boolean, UniqueConstraint, Enum
from sqlalchemy.dialects.postgresql import UUID
from .ltree_type import LTREE
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base


class ReviewStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"


class Folder(Base):
    """Folder model for organizing documents in a tree structure."""

    __tablename__ = "folders"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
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

    # Relationships
    repository = relationship("Repository", backref="documents")
    workspace = relationship("Workspace", backref="documents")
    folder = relationship("Folder", backref="documents")
    author = relationship("User", backref="authored_documents", foreign_keys=[author_id])
    locked_by = relationship("User", foreign_keys=[locked_by_id])
    # current_revision will be added after DocumentRevision

    def __repr__(self) -> str:
        return f"<Document(id={self.id}, title={self.title})>"


class DocumentRevision(Base):
    """Document revision model for immutable version history."""

    __tablename__ = "document_revisions"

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
    reviewer = relationship("User", backref="document_reviews")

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
    resolved = Column(Boolean, default=False, nullable=False)
    revision_number = Column(Integer, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    document = relationship("Document", backref="doc_comments")
    review = relationship("DocumentReview", backref="comments")
    author = relationship("User", backref="doc_comments_authored")

    def __repr__(self) -> str:
        return f"<DocumentComment(id={self.id}, document_id={self.document_id})>"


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

    def __repr__(self) -> str:
        return f"<SpecSection(id={self.id}, title={self.title}, status={self.status})>"


# Note: current_revision_id FK is already defined in Document class.
# The relationship is configured via backref on DocumentRevision.