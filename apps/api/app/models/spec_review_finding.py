"""Advisory spec-review findings (atlas #263 §3 — "documents should be compiled").

These are the JUDGMENTAL layer, deliberately separate from the deterministic lints in
``doc_rules`` (which surface on the readiness badge). Independent reviewer "lenses" (requirements,
security, architecture, acceptance) run in parallel and produce findings; a reconciliation pass
flags genuine CONFLICTS. Findings ADVISE only — they never gate release. A human resolves each
(accept / dismiss with a note), and that resolution is the recorded decision.
"""

import uuid

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, Index, func
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base

REVIEW_LENSES = ("requirements", "security", "architecture", "acceptance", "conflict")
REVIEW_STATUSES = ("open", "accepted", "dismissed")


class SpecReviewFinding(Base):
    __tablename__ = "spec_review_findings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    revision_id = Column(UUID(as_uuid=True), nullable=True)   # the revision reviewed (context only)
    lens = Column(String(24), nullable=False)                 # one of REVIEW_LENSES
    severity = Column(String(16), nullable=False, default="warning")  # info | warning
    title = Column(String(500), nullable=False)
    detail = Column(Text, nullable=False, default="")
    status = Column(String(16), nullable=False, default="open")       # one of REVIEW_STATUSES
    resolution = Column(Text, nullable=True)                  # the human's note when resolving
    resolved_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_spec_review_findings_doc_status", "document_id", "status"),
    )

    def __repr__(self) -> str:
        return f"<SpecReviewFinding(doc={self.document_id}, {self.lens}/{self.status})>"
