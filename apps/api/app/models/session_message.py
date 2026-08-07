"""Spec session messages — the shared, persisted conversation for a spec (atlas #464 P2).

A "session" ≈ the spec document: everyone viewing the doc sees the same conversation. Turns
(user prompts, assistant answers, system notes) are stored here and fanned out live over the
``run_stream`` broker on topic ``specsession:{document_id}`` — so all participants see each
other's messages in real time, with late-join replay via the stored list.
"""

import uuid

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, Index, func
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from ..core.database import Base

SESSION_MESSAGE_ROLES = ("user", "assistant", "system")


class SessionMessage(Base):
    __tablename__ = "session_messages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # The conversation this turn belongs to (atlas #527). Nullable during the rollout; every
    # new message sets it, and existing rows are backfilled by the migration.
    session_id = Column(
        UUID(as_uuid=True), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=True, index=True,
    )
    # The spec this turn is about, if any. Was NOT NULL when a session ≈ a document; now nullable
    # because a session can be a general chat with no spec. Kept for the spec's own thread view.
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=True, index=True,
    )
    # Who sent it — NULL for system messages (or a since-deleted user).
    author_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    role = Column(String(16), nullable=False)          # one of SESSION_MESSAGE_ROLES
    content = Column(Text, nullable=False, default="")
    meta = Column(JSONB, nullable=True)                # {kind, q, citations, run_id, ...}
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    session = relationship("ChatSession", back_populates="messages")

    __table_args__ = (
        Index("ix_session_messages_doc_created", "document_id", "created_at"),
        Index("ix_session_messages_session_created", "session_id", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<SessionMessage(session={self.session_id}, doc={self.document_id}, {self.role})>"
