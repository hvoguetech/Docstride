"""Rounds and hand-offs (docs/agent-loop-plan.md, step 2).

Work on one issue is a loop, not a line: implement → build → test → review, then again when a person
sends it back. A **round** is one iteration (1, 2, 3 …) and stores the phases in effect when it opened.
A **hand-off** passes one phase of a round to its owner — an agent role, a named agent or a person — about
a commit, an artifact or a PR. The open hand-off (pending, or claimed by someone working it) is whose turn
it is. Driven by ``services/rounds.py``.
"""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from ..core.database import Base

ROUND_TRIGGERS = ("initial", "send_back", "feedback", "check_failed", "spec_change", "reopened")
ROUND_OUTCOMES = ("handed_off", "sent_back", "check_failed", "accepted", "superseded")
HANDOFF_TO_KINDS = ("agent_role", "agent", "person")
HANDOFF_STATUSES = ("pending", "claimed", "done", "failed", "cancelled")
OPEN_HANDOFF = ("pending", "claimed")


class IssueRound(Base):
    __tablename__ = "issue_rounds"
    __table_args__ = (UniqueConstraint("issue_id", "number", name="uq_issue_rounds_issue_number"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True)
    number = Column(Integer, nullable=False)
    phases = Column(JSONB, nullable=False)                # the phases in effect when the round opened
    opened_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    opened_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    trigger = Column(String(20), nullable=False, default="initial", server_default="initial")
    goal = Column(Text, nullable=True)                    # e.g. the send-back reason
    closed_at = Column(DateTime(timezone=True), nullable=True)
    closed_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    outcome = Column(String(20), nullable=True)           # ROUND_OUTCOMES
    # The issue's plan as it stood when the round ended (step 4): {steps: [{title, detail, status}], done,
    # total, skipped, version}. NULL = the issue had no plan then (or the round ended before this existed).
    plan_snapshot = Column(JSONB, nullable=True)

    opened_by = relationship("User", foreign_keys=[opened_by_id])
    closed_by = relationship("User", foreign_keys=[closed_by_id])
    handoffs = relationship("Handoff", back_populates="round", order_by="Handoff.created_at",
                            cascade="all, delete-orphan")


class Handoff(Base):
    __tablename__ = "handoffs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    round_id = Column(UUID(as_uuid=True), ForeignKey("issue_rounds.id", ondelete="CASCADE"), nullable=False, index=True)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False)
    phase_key = Column(String(40), nullable=False)
    from_actor_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    to_kind = Column(String(16), nullable=False)          # HANDOFF_TO_KINDS
    to_role = Column(String(40), nullable=True)
    to_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    about = Column(JSONB, nullable=True)                  # {commit, artifact_id, pr}
    status = Column(String(16), nullable=False, default="pending", server_default="pending")
    claimed_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    claimed_at = Column(DateTime(timezone=True), nullable=True)
    done_at = Column(DateTime(timezone=True), nullable=True)
    result = Column(JSONB, nullable=True)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    round = relationship("IssueRound", back_populates="handoffs")
    from_actor = relationship("User", foreign_keys=[from_actor_id])
    to_user = relationship("User", foreign_keys=[to_user_id])
    claimed_by = relationship("User", foreign_keys=[claimed_by_id])


def _tag_round(mapper, connection, target) -> None:
    """Tag a new comment / link / input / plan step with the issue's open round (if any)."""
    if getattr(target, "round_id", None) is not None or getattr(target, "issue_id", None) is None:
        return
    from sqlalchemy import select
    target.round_id = connection.execute(
        select(IssueRound.id).where(IssueRound.issue_id == target.issue_id, IssueRound.closed_at.is_(None))
        .order_by(IssueRound.number.desc()).limit(1)).scalar()


def register_round_tagging(*models) -> None:
    from sqlalchemy import event
    for model in models:
        if not event.contains(model, "before_insert", _tag_round):
            event.listen(model, "before_insert", _tag_round)
