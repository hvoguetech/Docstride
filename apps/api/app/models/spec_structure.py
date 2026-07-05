"""Spec structure checks — per-required-element coverage of a spec against its TYPE's rubric.

The objective behind suggestions (Notion-inspired #4): a spec of a given type (e.g. a
backend-development spec) must contain a known set of structural elements (Goal, API
contract, Permissions, Error handling, Tests, …). An agent maps the spec's content onto
that rubric and records, per element, whether it is present / weak / missing — the gaps
become the suggestions. Advisory: nothing gates on it (the human decides).

Revision-anchored + upsert per (revision, element_key), exactly like SpecQualityScore.
"""

from sqlalchemy import (
    Column, String, Text, DateTime, ForeignKey, UniqueConstraint, Integer,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# Per-element verdicts the analysis agent assigns.
STRUCTURE_STATUSES = ("present", "weak", "missing")


class SpecStructureCheck(Base):
    """One required-element verdict for one document revision."""

    __tablename__ = "spec_structure_checks"

    __table_args__ = (
        UniqueConstraint("revision_id", "element_key", name="uq_spec_structure_revision_element"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    revision_id = Column(
        UUID(as_uuid=True), ForeignKey("document_revisions.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    category_slug = Column(String(80), nullable=True)     # the rubric used (spec type)
    element_key = Column(String(60), nullable=False)      # e.g. 'api_contract'
    element_title = Column(String(120), nullable=False)   # e.g. 'API contract'
    position = Column(Integer, nullable=False, default=0, server_default="0")  # rubric order
    status = Column(String(12), nullable=False)           # present | weak | missing
    rationale = Column(Text, nullable=True)
    evidence_span = Column(Text, nullable=True)
    suggestion = Column(Text, nullable=True)              # concrete edit to close the gap
    model = Column(String(100), nullable=True)
    prompt_key = Column(String(80), nullable=True)
    prompt_version = Column(Integer, nullable=True)
    prompt_scope = Column(String(20), nullable=True)
    checked_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    document = relationship("Document", backref="structure_checks")
    revision = relationship("DocumentRevision")

    def __repr__(self) -> str:
        return f"<SpecStructureCheck(element={self.element_key}, status={self.status})>"
