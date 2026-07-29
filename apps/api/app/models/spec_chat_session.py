"""Spec chat session state (atlas #481) — per-document continuity for the agentic spec chat.

The human-visible conversation lives in ``session_messages`` (doc-scoped). This table holds the
AGENT's execution continuity for that conversation: the warm Freestyle VM + the Claude Agent SDK
session id, so each follow-up turn RESUMES the same session in the same VM instead of starting cold
(atlas #480 warm-VM reuse + resume). One row per document ("a session ≈ the spec document").

Ephemeral by nature — if the VM is gone the ids simply don't resolve and the next turn starts fresh;
this is a cache/pointer, not a source of truth (the transcript + spec revisions are).
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base


class SpecChatSession(Base):
    __tablename__ = "spec_chat_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False, unique=True, index=True,
    )
    vm_id = Column(String(128), nullable=True)            # warm Freestyle VM to reuse (#308)
    sdk_session_id = Column(String(128), nullable=True)   # Claude Agent SDK session to resume (#480)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SpecChatSession(doc={self.document_id}, vm={self.vm_id})>"
