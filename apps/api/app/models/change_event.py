"""ChangeEvent — a signal that may invalidate or change an active spec (SpecOps, atlas #607/#608).

The core SpecOps move: when new information arrives (a customer request, an API change, an
engineering constraint, a competitor move), DON'T edit the spec directly. Capture it first as a
change event tied to the spec, then run Impact Analysis to see which acceptance criteria / spec
sections it affects — with severity + a one-line rationale each. The PM reviews an impact graph,
not a 30-page PRD reread. Additive + ``create_all``-friendly (no DB enum), mirroring the
decisions/proposals convention so a fresh dev DB stays migration-free.
"""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from ..core.database import Base

# Lifecycle (validated at the service layer; no DB enum).
#   impact_required — captured, not yet analyzed.
#   analyzed        — impact report computed (see ``impact``).
#   applied         — a spec revision was made from this change (P2 #609).
#   dismissed       — reviewed, no change needed.
CHANGE_STATUSES = ("impact_required", "analyzed", "applied", "dismissed")


class ChangeEvent(Base):
    """A captured signal against a spec, plus its computed impact on that spec's objects."""

    __tablename__ = "change_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    # Stable per-document human ref ('CHG-1', 'CHG-2', …), assigned at creation.
    ref = Column(String(32), nullable=True, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True, index=True)
    # The spec this change relates to.
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(500), nullable=True)
    source = Column(String(255), nullable=True)          # e.g. "Stripe API announcement"
    # The source's stable id for this signal (Slack ts, Linear/Jira key, webhook delivery id) — lets
    # automated ingestion be idempotent: (workspace, source, external_ref) is treated as one signal.
    external_ref = Column(String(255), nullable=True, index=True)
    source_material = Column(Text, nullable=True)        # the raw signal: pasted text / URL
    # Optional reference/evidence document — a workspace doc that IS the source (atlas #609). The
    # decision recorded on apply cites it, so a conclusion links to its supporting doc.
    source_document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True)
    occurred_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(24), nullable=False, default="impact_required", index=True)
    # Impact report: [{target_type: 'ac'|'section', target_id, target_ref, severity: 'high'|'medium'|'low', rationale}]
    impact = Column(JSONB, nullable=True)
    # Proposed addendum (atlas #609): {addendum: markdown, summary}. PM reviews → apply → new revision.
    proposal = Column(JSONB, nullable=True)
    # The decision recorded when this change was applied (the "why did we change this?" answer).
    decision_id = Column(
        UUID(as_uuid=True), ForeignKey("decisions.id", ondelete="SET NULL"), nullable=True)
    analyzed_at = Column(DateTime(timezone=True), nullable=True)
    created_by = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Two FKs point at documents (document_id + source_document_id), so the relationship MUST name
    # which one it follows — else mapper configuration raises AmbiguousForeignKeysError for the whole
    # app (every ORM query fails once mappers configure).
    document = relationship("Document", foreign_keys=[document_id])

    def __repr__(self) -> str:
        return f"<ChangeEvent(id={self.id}, ref={self.ref}, doc={self.document_id}, status={self.status})>"
