"""Note model — a lightweight, personal note captured from a conversation (atlas #169/#170).

Unlike a Document (governed: categories, revisions, verification, retrieval authority,
supersede/deprecate), a Note is a low-ceremony scratchpad: personal by default, optionally
shared to the workspace, optionally linked to an issue/doc/PR. Notes never feed agent context
(``assemble_context``) — a separate "promote → research-note document" action (see epic #169)
exists for anything that should become governed, retrievable knowledge.
"""

from sqlalchemy import (
    Column,
    String,
    Text,
    DateTime,
    Boolean,
    Integer,
    ForeignKey,
    Index,
    JSON,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# Where the note was created from. Validated at the API layer; stored for provenance.
NOTE_SOURCES = ("claude-code", "web", "api")


class Note(Base):
    __tablename__ = "notes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    # Scope — repo-scoped like the rest of the API, with a denormalized workspace id for fast
    # tenant filters (mirrors the mentions/attachments pattern).
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workspace_id = Column(UUID(as_uuid=True), nullable=True)

    # Ownership — personal by default; ``is_shared`` exposes the note read-only to the workspace.
    author_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    is_shared = Column(Boolean, nullable=False, server_default="false", default=False)

    # Content.
    title = Column(String(512), nullable=True)
    body = Column(Text, nullable=False)
    tags = Column(JSON, nullable=False, server_default="[]", default=list)  # list[str]
    source = Column(String(32), nullable=True)  # one of NOTE_SOURCES

    # Optional links — a note is free-floating by default (attached to none of these).
    issue_number = Column(Integer, nullable=True)
    doc_id = Column(UUID(as_uuid=True), nullable=True)
    pr_url = Column(String(1024), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    author = relationship("User", foreign_keys=[author_id])

    __table_args__ = (
        Index("ix_notes_repo_author", "repository_id", "author_id"),
        Index("ix_notes_repo_shared", "repository_id", "is_shared"),
        Index("ix_notes_repo_created", "repository_id", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<Note(id={self.id}, repo={self.repository_id}, author={self.author_id}, shared={self.is_shared})>"
