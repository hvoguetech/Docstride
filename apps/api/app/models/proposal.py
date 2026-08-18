"""Proposal — the AI-PM governance wrapper (atlas #361, AI-PM Phase 1).

A first-class row for anything the AI PM (or an agent) suggests: a typed ``payload`` + ``rationale``
that stays ``pending`` until a human decides (accept/reject with a reason). It unifies today's
scattered per-artifact "proposed" states (SpecQuestion, RunLesson, TestCaseSpec) at the governance
layer and is the substrate the Phase-2 trust ladder computes acceptance rates from. Deciding is
human-gated at the API layer; nothing here auto-acts.
"""

import uuid

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship

from ..core.database import Base

# Allowlisted kinds — what the AI PM may propose (validated at the API layer; no DB enum so
# create_all on a fresh dev DB stays migration-free, matching the repo convention).
PROPOSAL_KINDS = (
    "decomposition_plan",
    "ac_finalization",
    "roadmap_order",
    "blocker_answer",
    "dedup_merge",
    "conflict_resolution",
    "direction_nomination",
    "template_amendment",
    "measurement_result",
)
PROPOSAL_STATUSES = ("pending", "accepted", "rejected", "expired", "superseded")


class Proposal(Base):
    """A governed AI-PM suggestion: typed payload + rationale, pending until a human decides."""

    __tablename__ = "proposals"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    # Tenant scoping (mirrors other models for _accessible_repo_ids); nullable so a
    # workspace-level proposal need not name a repo.
    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )

    kind = Column(String(40), nullable=False, index=True)   # one of PROPOSAL_KINDS
    payload = Column(JSONB, nullable=True)                   # typed by kind
    rationale = Column(Text, nullable=True)                  # why the AI proposed it (inspectable)
    status = Column(String(16), nullable=False, default="pending", index=True)  # PROPOSAL_STATUSES

    proposed_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decision_reason = Column(Text, nullable=True)            # captured on accept/reject (training signal)
    expires_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    repository = relationship("Repository")
    workspace = relationship("Workspace")

    __table_args__ = (
        Index("ix_proposals_repo_status", "repository_id", "status"),
        Index("ix_proposals_kind_status", "kind", "status"),
    )

    def __repr__(self) -> str:
        return f"<Proposal(id={self.id}, kind={self.kind}, status={self.status})>"
