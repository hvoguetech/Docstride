"""Chat sessions — first-class, workspace-scoped conversations (atlas #527).

A session is no longer "≈ a document". It's a standalone conversation that may or may not be
about a spec: it lives in a workspace, can optionally be grounded in a project (repository),
and can later be *promoted* into a spec — at which point ``document_id`` points at the spec it
became. ``SessionMessage`` rows now key on ``session_id`` (the document link on a message is
kept only for back-compat / the spec's own thread).

This unifies the old doc-bound threads: every document that had a conversation gets a
ChatSession (document_id set), so "past sessions" is simply the list of ChatSessions.
"""

import uuid

from sqlalchemy import Column, String, DateTime, ForeignKey, Index, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from ..core.database import Base


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Primary scope. Nullable only so legacy repo-owned docs with no workspace can still be
    # backfilled; every session created through the API carries one.
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True, index=True,
    )
    # Optional project grounding (code + specs context). NULL = a general, project-less chat.
    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    # The spec this session became / is bound to. NULL until promoted to a spec.
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    # Optional Product scope (atlas — Flow 2 / enhance). When set, chat replies ground on this
    # product's Product Model (identity/personas/features/glossary/decisions/open questions). NULL = a
    # chat not tied to a product.
    product_id = Column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    title = Column(String(200), nullable=True)
    # Optional user-defined folder name for grouping chats in the Builder rail (atlas). Flat named
    # buckets per workspace ("Pinned", "test", …); NULL = ungrouped.
    folder = Column(String(100), nullable=True, index=True)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    workspace = relationship("Workspace")
    repository = relationship("Repository")
    document = relationship("Document")
    product = relationship("Product")
    created_by = relationship("User")
    messages = relationship("SessionMessage", back_populates="session", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_chat_sessions_workspace_updated", "workspace_id", "updated_at"),
    )

    def __repr__(self) -> str:
        return f"<ChatSession(id={self.id}, doc={self.document_id})>"
