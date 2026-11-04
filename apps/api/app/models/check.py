"""Checks (docs/agent-loop-plan.md, step 3): a verification result as data.

What ran (``kind``: unit tests, e2e, device test, lint, CI, manual QA, AC verification), against what
(``target``: an artifact or a commit), by whom, in which round and phase, with what result (pass / fail /
error / skipped), a summary, an optional report, and optionally the acceptance criterion it verifies.
A failed check opens the next round (``opened_round_id``) — or, past the workspace's round limit, waits
for the accountable person. Recorded through ``services/checks.py``.
"""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from ..core.database import Base

CHECK_STATUSES = ("pass", "fail", "error", "skipped")


class Check(Base):
    __tablename__ = "checks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False)
    round_id = Column(UUID(as_uuid=True), ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True, index=True)
    phase_key = Column(String(40), nullable=True)
    kind = Column(String(40), nullable=False)
    target = Column(JSONB, nullable=True)                # {artifact_id, commit}
    run_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    run_id = Column(UUID(as_uuid=True), nullable=True)
    status = Column(String(16), nullable=False)          # CHECK_STATUSES
    summary = Column(Text, nullable=True)
    report_artifact_id = Column(UUID(as_uuid=True), ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True)
    acceptance_criterion_id = Column(UUID(as_uuid=True), ForeignKey("acceptance_criteria.id", ondelete="SET NULL"), nullable=True)
    opened_round_id = Column(UUID(as_uuid=True), ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    run_by = relationship("User", foreign_keys=[run_by_id])
    round = relationship("IssueRound", foreign_keys=[round_id])
    opened_round = relationship("IssueRound", foreign_keys=[opened_round_id])
