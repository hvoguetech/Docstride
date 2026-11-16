"""Attachment model — a file uploaded to a comment or body (atlas #156).

The blob lives in object storage (``blob_key``); this row holds queryable metadata
and a polymorphic link to its source, set when the comment/body is saved. An
attachment created during compose is unlinked (``source_type``/``source_id`` NULL)
until ``services.attachments.link_attachments`` binds it.
"""

from sqlalchemy import (
    Column,
    String,
    Text,
    Integer,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    CheckConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# Where an attachment is linked (validated at the service layer).
ATTACHMENT_SOURCE_TYPES = ("issue_comment", "doc_comment", "issue_body", "spec_body", "feedback_item")

# An issue file's version status (docs/agent-work-journal-plan.md, part I).
FILE_STATUSES = ("current", "superseded", "deprecated")


class Attachment(Base):
    __tablename__ = "attachments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    # A file belongs to a repository (issues, repo documents) OR to a workspace (workspace documents have
    # no repository). At least one is set — enforced by ck_attachments_owner.
    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True, index=True
    )
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True, index=True
    )
    uploader_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    filename = Column(String(512), nullable=False)
    content_type = Column(String(255), nullable=True)
    size_bytes = Column(Integer, nullable=False, default=0, server_default="0")
    is_image = Column(Boolean, nullable=False, default=False, server_default="false")
    blob_key = Column(String(1024), nullable=True)   # NULL for document / link attachments
    # What this attachment is: an uploaded/copied file, a version-pinned document card, or a link.
    kind = Column(String(16), nullable=False, default="file", server_default="file")  # file | document | link
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    revision_number = Column(Integer, nullable=True)
    url = Column(Text, nullable=True)
    title = Column(String(512), nullable=True)

    # Versions (part I): every version of one logical file shares ``asset_id`` (v1's own id). Uploading
    # a new version supersedes the previous one; nothing is deleted.
    asset_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    version = Column(Integer, nullable=False, default=1, server_default="1")
    supersedes_id = Column(UUID(as_uuid=True), ForeignKey("attachments.id", ondelete="SET NULL"), nullable=True)
    status = Column(String(16), nullable=False, default="current", server_default="current")  # FILE_STATUSES
    note = Column(Text, nullable=True)
    sha256 = Column(String(64), nullable=True)
    deprecated_reason = Column(Text, nullable=True)
    status_changed_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    status_changed_at = Column(DateTime(timezone=True), nullable=True)

    # Polymorphic source link — NULL until the comment/body is saved.
    source_type = Column(String(32), nullable=True)  # one of ATTACHMENT_SOURCE_TYPES
    source_id = Column(UUID(as_uuid=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    uploader = relationship("User", foreign_keys=[uploader_id])

    @property
    def logical_id(self):
        return self.asset_id or self.id

    __table_args__ = (
        Index("ix_attachments_source", "source_type", "source_id"),
        CheckConstraint("repository_id IS NOT NULL OR workspace_id IS NOT NULL", name="ck_attachments_owner"),
    )

    def __repr__(self) -> str:
        return f"<Attachment(id={self.id}, {self.filename!r}, src={self.source_type}:{self.source_id})>"
