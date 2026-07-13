"""Spec attribute quality scores — advisory per-revision LLM scoring of a spec document.

One row per (revision, attribute). ADVISORY ONLY: nothing in the readiness lifecycle or
close gate reads these (the deterministic contradiction gate is what blocks). See
docs/spec-attribute-scoring-plan.md.

Revision-anchored (like AgentRun.spec_revision_id) so scores are comparable across edits
and a re-score upserts in place rather than duplicating.
"""

from sqlalchemy import (
    Column, String, Integer, Text, Boolean, DateTime, ForeignKey, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func, text
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# The fixed v1 attribute set (docs/spec-attribute-scoring-plan.md §3). Kept here as the
# single source of truth the scorer prompts for and the reader aggregates over.
SPEC_QUALITY_ATTRIBUTES = (
    "clarity",
    "completeness",
    "testability",
    "ac_coverage",
    "scope_boundedness",
    "dependency_explicitness",
)


class SpecQualityScore(Base):
    """An LLM-assigned 0–100 score for one quality attribute of one document revision."""

    __tablename__ = "spec_quality_scores"

    # A revision is scored at most once per attribute; re-scoring upserts (the service
    # relies on this to refresh in place rather than pile up duplicate rows).
    __table_args__ = (
        UniqueConstraint("revision_id", "attribute", name="uq_spec_score_revision_attr"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision_id = Column(
        UUID(as_uuid=True),
        ForeignKey("document_revisions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attribute = Column(String(40), nullable=False)        # one of SPEC_QUALITY_ATTRIBUTES
    score = Column(Integer, nullable=False)               # 0..100 (clamped by the service)
    rationale = Column(Text, nullable=True)               # one-line LLM justification
    evidence_span = Column(Text, nullable=True)           # cited span (may be unverified)
    span_verified = Column(Boolean, nullable=False, default=False, server_default=text("false"))  # span re-verified as substring
    model = Column(String(100), nullable=True)            # model id that produced the score
    # Prompt provenance (docs/prompt-registry-plan.md): which prompt version produced this.
    prompt_key = Column(String(80), nullable=True)        # e.g. 'spec.scoring'
    prompt_version = Column(Integer, nullable=True)       # 0 == code default
    prompt_scope = Column(String(20), nullable=True)      # repository | workspace | platform | code
    scored_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    document = relationship("Document", backref="quality_scores")
    revision = relationship("DocumentRevision")

    def __repr__(self) -> str:
        return f"<SpecQualityScore(attr={self.attribute}, score={self.score})>"
