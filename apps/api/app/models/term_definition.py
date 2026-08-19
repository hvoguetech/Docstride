"""TermDefinition — a first-class, AUTHORED glossary definition (atlas #642, part of #629).

The knowledge-graph glossary is otherwise *extracted* (an LLM pulls term labels out of doc text, no
definition). This is the human-authored source of truth for what a term MEANS — written once, referenced
inline from PRDs via `[[Term]]`. It doubles as the term's verification-status: a definition authored by a
human is ``verified`` (top trust); one drafted by an agent is ``suggested`` until a human confirms it.
Workspace-scoped (the glossary is per-workspace; docs may be repo-less).
"""

import uuid

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..core.database import Base

TERM_DEFINITION_STATUSES = ("suggested", "verified")


class TermDefinition(Base):
    """One authored definition: the canonical meaning of ``term_id`` in a workspace's glossary."""

    __tablename__ = "term_definitions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    term_id = Column(String(300), nullable=False)            # graph Term node id (ns:term:<slug>)
    label = Column(String(200), nullable=False)
    definition = Column(Text, nullable=False)
    status = Column(String(16), nullable=False, default="suggested")  # TERM_DEFINITION_STATUSES

    authored_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    __table_args__ = (
        # one definition per term, per tenant — re-defining updates in place
        UniqueConstraint("workspace_id", "term_id", name="uq_term_definition_ws_term"),
        Index("ix_term_definitions_workspace_id", "workspace_id"),
    )

    def __repr__(self) -> str:
        return f"<TermDefinition(ws={self.workspace_id}, {self.term_id}, {self.status})>"
