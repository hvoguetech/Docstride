"""Mention model — a resolved ``@username`` mention (atlas #149).

One row per (source, mentioned user). Written on comment/body save by
``services.mentions.sync_mentions``; read by the mention inbox (#154). The
``is_read`` / ``read_at`` fields make a mention-only inbox possible without a
separate Notification model.
"""

from sqlalchemy import (
    Column,
    String,
    DateTime,
    Boolean,
    ForeignKey,
    Index,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# Where a mention lives. Kept as plain strings (validated at the service layer).
# ``doc_share`` is a non-@-mention notification: someone granted you access to a document
# (e.g. /invite in the Builder) — it lands in the same inbox so the grantee is actually told.
# ``chat_ask`` is the "Ask" CTA on a chat conversation: someone pulled you into a chat and
# wants your input — same programmatic (non-text-parsed) shape as ``doc_share``. ``source_id``
# is the ask MESSAGE id, so a second Ask to the same person creates a fresh notification.
# ``approval_gate`` (atlas #679): a document-approval workflow gate FAILED and you're the responsible
# person — resolve the posted question on the doc. ``source_id`` is the doc id (deep-link to it).
MENTION_SOURCE_TYPES = ("issue_comment", "doc_comment", "issue_body", "spec_body", "doc_share",
                        "chat_ask", "approval_gate")


class Mention(Base):
    __tablename__ = "mentions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    # The text that carried the mention.
    source_type = Column(String(32), nullable=False)  # one of MENTION_SOURCE_TYPES
    source_id = Column(UUID(as_uuid=True), nullable=False)

    # Denormalized scoping for fast inbox/tenant filters.
    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True
    )
    workspace_id = Column(UUID(as_uuid=True), nullable=True)

    # Who was mentioned / who mentioned them.
    mentioned_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    author_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # Inbox read-state.
    is_read = Column(Boolean, nullable=False, server_default="false", default=False)
    read_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    mentioned_user = relationship("User", foreign_keys=[mentioned_user_id])
    author = relationship("User", foreign_keys=[author_id])

    __table_args__ = (
        UniqueConstraint("source_type", "source_id", "mentioned_user_id", name="uq_mention_source_user"),
        Index("ix_mentions_source", "source_type", "source_id"),
        Index("ix_mentions_recipient_read", "mentioned_user_id", "is_read"),
        Index("ix_mentions_recipient_created", "mentioned_user_id", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<Mention(id={self.id}, {self.source_type}:{self.source_id} -> {self.mentioned_user_id})>"
