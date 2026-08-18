"""TermAlias — a persisted, human-confirmed glossary merge (atlas #637, slice 2 of #629).

Slice 1 (#636) only *suggests* that two glossary terms are the same concept (OMS ↔ Order Management
System). This is the durable record of a human CONFIRMING one such merge: a per-workspace alias from the
absorbed term's graph node id to the canonical one. Atlas re-applies these aliases on every graph
reindex, so an approved merge SURVIVES the 6h reconcile (the graph is a derived read-model, not the
source of truth). Created only via an accepted ``dedup_merge`` proposal — never by an agent directly.
"""

import uuid

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..core.database import Base


class TermAlias(Base):
    """One confirmed merge: ``alias_term_id`` (the absorbed Term node) folds into ``canonical_term_id``."""

    __tablename__ = "term_aliases"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # Graph Term node ids (ns:term:<slug>). The alias is the losing/absorbed term; canonical survives.
    alias_term_id = Column(String(300), nullable=False)
    canonical_term_id = Column(String(300), nullable=False)
    alias_label = Column(String(200), nullable=False)
    canonical_label = Column(String(200), nullable=False)

    reason = Column(Text, nullable=True)                     # the approver's rationale (from the proposal)
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        # one canonical target per absorbed term, per tenant — re-approving updates in place
        UniqueConstraint("workspace_id", "alias_term_id", name="uq_term_alias_ws_alias"),
        Index("ix_term_aliases_workspace_id", "workspace_id"),
    )

    def __repr__(self) -> str:
        return f"<TermAlias(ws={self.workspace_id}, {self.alias_term_id}→{self.canonical_term_id})>"
