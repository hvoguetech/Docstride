"""Triage analysis for a support ticket — the output of the triage pipeline.

One row per ticket. The fuzzy fields (intent, category, severity, affected
functionality, blast radius, sentiment) are LLM-EXTRACTED from the ticket text in
the Understand step (they don't exist as structured input). The decisions
(priority, routing) are computed deterministically from those signals + the
customer tier, so they're consistent, auditable, and overridable.
"""

from sqlalchemy import Column, String, Text, Float, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# Vocabulary (validated at the service layer; stored as plain strings).
TICKET_CATEGORIES = ("bug", "feature", "outage", "config", "billing",
                     "documentation", "question", "other")
SEVERITIES = ("critical", "high", "medium", "low", "unknown")
BLAST_RADII = ("widespread", "multiple", "single", "unknown")
CUSTOMER_TIERS = ("enterprise", "business", "standard", "free")
PRIORITIES = ("P0", "P1", "P2", "P3")
# "AI response" intentionally excluded — no auto-reply destination.
ROUTING_DESTINATIONS = ("engineering", "product", "customer_success",
                        "support_engineer", "human_triage")


class TicketAnalysis(Base):
    """The triage pipeline's verdict for one ticket (proposed; agents may correct)."""

    __test__ = False
    __tablename__ = "ticket_analysis"

    # `ticket_id` already carries unique=True + index=True (→ a unique index); the migration
    # ALSO created this separately-named unique constraint. Declare it so the model matches.
    __table_args__ = (
        UniqueConstraint("ticket_id", name="uq_ticket_analysis_ticket"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    ticket_id = Column(
        UUID(as_uuid=True),
        ForeignKey("support_tickets.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    # Understand (LLM-extracted from text)
    intent_summary = Column(Text, nullable=True)
    category = Column(String(32), nullable=True)        # one of TICKET_CATEGORIES
    entities = Column(JSONB, nullable=True)
    sentiment = Column(String(16), nullable=True)
    severity = Column(String(16), nullable=True)        # one of SEVERITIES (extracted)
    affected_functionality = Column(Text, nullable=True)
    blast_radius = Column(String(16), nullable=True)    # one of BLAST_RADII (extracted)
    understand_confidence = Column(Float, nullable=True)

    # Known issue (reuses dedup + Onyx KB)
    known_issue_ticket_id = Column(
        UUID(as_uuid=True),
        ForeignKey("support_tickets.id", ondelete="SET NULL"),
        nullable=True,
    )
    known_issue_confidence = Column(Float, nullable=True)
    kb_citations = Column(JSONB, nullable=True)

    # Impact (deterministic: tier × severity × blast)
    customer_tier = Column(String(16), nullable=True)   # snapshot at analysis time
    priority = Column(String(4), nullable=True)         # one of PRIORITIES

    # Routing (deterministic policy)
    routing_destination = Column(String(32), nullable=True)
    routing_reason = Column(Text, nullable=True)

    model = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    ticket = relationship("SupportTicket", foreign_keys=[ticket_id], backref="analysis")

    def __repr__(self) -> str:
        return (f"<TicketAnalysis(ticket={self.ticket_id}, category={self.category}, "
                f"priority={self.priority}, route={self.routing_destination})>")
