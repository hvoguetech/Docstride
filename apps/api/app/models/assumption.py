"""Assumption — a first-class product assumption on a spec (SpecOps, atlas #611).

A spec doesn't just state requirements; it rests on assumptions ("Stripe supports org-level billing").
Making assumptions explicit + tracking their validation state lets the harness surface "unvalidated
assumptions" and "assumptions at risk" (feeds readiness), and lets Impact Analysis flag when a change
puts an assumption at risk. Evidence backing an assumption is a note + an optional workspace doc.
Additive + ``create_all``-friendly (no DB enum), mirroring the change_events/decisions convention.
"""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from ..core.database import Base

# Validation lifecycle (validated at the service layer; no DB enum).
#   unvalidated — stated, not checked.
#   validated   — confirmed (with evidence).
#   at_risk     — a change or signal calls it into question.
#   invalidated — shown to be false → the spec must adapt.
ASSUMPTION_STATUSES = ("unvalidated", "validated", "at_risk", "invalidated")


class Assumption(Base):
    """A product assumption a spec depends on, with its validation state + backing evidence."""

    __tablename__ = "assumptions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    ref = Column(String(32), nullable=True, index=True)          # 'ASM-1', 'ASM-2', … per document
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True, index=True)
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    statement = Column(Text, nullable=False)
    status = Column(String(16), nullable=False, default="unvalidated", index=True)
    note = Column(Text, nullable=True)                           # validation rationale / evidence note
    # Optional evidence document backing (or refuting) the assumption.
    evidence_document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    created_by = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Two FKs point at documents (document_id + evidence_document_id) → name the one this follows,
    # else mapper configuration raises AmbiguousForeignKeysError app-wide (cf. change_event.py).
    document = relationship("Document", foreign_keys=[document_id])

    def __repr__(self) -> str:
        return f"<Assumption(id={self.id}, ref={self.ref}, status={self.status})>"
