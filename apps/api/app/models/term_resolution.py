"""TermResolution — a persisted, human-confirmed conflict resolution (atlas #641, part of #629).

Slice #639 only *detects* that a glossary term is defined divergently across documents. This is the
durable record of a human RESOLVING one such conflict: the authoritative definition they declared for a
term, per workspace. Two effects: (1) it stops the conflict from being re-surfaced (detection skips
resolved term_ids, so it survives the 6h reconcile); (2) accepting the `conflict_resolution` proposal
auto-captures a governance Decision — accountability sits with the human who chose. Created only via an
accepted proposal, never by an agent directly.
"""

import uuid

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..core.database import Base


class TermResolution(Base):
    """One resolved conflict: the canonical definition a human declared for ``term_id``."""

    __tablename__ = "term_resolutions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    term_id = Column(String(300), nullable=False)            # graph Term node id (ns:term:<slug>)
    label = Column(String(200), nullable=False)
    canonical_definition = Column(Text, nullable=False)      # the authoritative meaning the human declared

    reason = Column(Text, nullable=True)                     # the approver's rationale (from the proposal)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        # one resolution per term, per tenant — re-resolving updates in place
        UniqueConstraint("workspace_id", "term_id", name="uq_term_resolution_ws_term"),
        Index("ix_term_resolutions_workspace_id", "workspace_id"),
    )

    def __repr__(self) -> str:
        return f"<TermResolution(ws={self.workspace_id}, {self.term_id})>"
