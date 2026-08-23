"""TermBlocklist — a persisted, human-confirmed glossary SUPPRESSION (atlas #664/#665, part of #629).

The glossary is enriched from many sources (doc term-extraction, business-profile seeding, authored
definitions). A human may decide a term shouldn't appear. Suppressing it from the derived graph alone
isn't enough — re-ingesting its source docs re-extracts it. This is the DURABLE record that a term was
suppressed: Atlas re-applies the blocklist on every ``/extract-terms`` (like a term alias, #637), so a
suppressed term stays out across reindex/reconcile. Two modes (atlas #665):

  * ``soft`` — HIDE from the glossary but KEEP the authored definition (data preserved). Restoring it
    (un-block) brings the term + its definition straight back.
  * ``hard`` — PURGE: also delete the authored/suggested definition (data gone). Un-blocking only lets
    it be re-extracted from docs again; the deleted definition is not restored.

Both modes delete the live graph node and are re-applied on every extraction. Human-only (suppressing a
vouched-for term reassigns accountability).
"""

import uuid

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..core.database import Base

TERM_BLOCKLIST_MODES = ("soft", "hard")


class TermBlocklist(Base):
    """One suppressed glossary term: ``term_id`` (the graph Term node id) is hidden for this workspace.
    ``mode`` = soft (definition kept, hidden) | hard (definition deleted, purged)."""

    __tablename__ = "term_blocklist"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    term_id = Column(String(300), nullable=False)          # graph Term node id (ns:term:<slug>)
    label = Column(String(200), nullable=False)            # last-known label (for the removed-terms list)
    # 'soft' = hidden but the authored definition is kept; 'hard' = definition also deleted (purge).
    mode = Column(String(10), nullable=False, server_default="hard")
    reason = Column(Text, nullable=True)                   # optional rationale
    blocked_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        # one blocklist entry per term, per tenant — removing again is idempotent
        UniqueConstraint("workspace_id", "term_id", name="uq_term_blocklist_ws_term"),
        Index("ix_term_blocklist_workspace_id", "workspace_id"),
    )

    def __repr__(self) -> str:
        return f"<TermBlocklist(ws={self.workspace_id}, term={self.term_id})>"
