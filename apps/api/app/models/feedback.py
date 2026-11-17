"""Feedback items (docs/agent-loop-plan.md, step 5): one review remark as data.

What it's about (``about``: a build ``{artifact_id}``, an acceptance criterion ``{ac_id, ac_ref}``, a place in
the code ``{file, line}``, or ``{kind: "general"}``), the remark, how much it matters (blocker / should / nit),
where it stands (open / addressed / wont_fix / needs_more), the round it was given in, and who addressed it in
which round with what (``resolved_by``: ``{commit, pr, artifact_id, note}``). An open blocker keeps the issue
from being done. Written through ``services/feedback.py``.
"""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from ..core.database import Base

FEEDBACK_SEVERITIES = ("blocker", "should", "nit")
FEEDBACK_STATUSES = ("open", "addressed", "wont_fix", "needs_more")
RESOLVED_STATUSES = ("addressed", "wont_fix")


class FeedbackItem(Base):
    __tablename__ = "feedback_items"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False)
    round_id = Column(UUID(as_uuid=True), ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True)
    author_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    about = Column(JSONB, nullable=True)
    body = Column(Text, nullable=False)
    severity = Column(String(16), nullable=False, default="should", server_default="should")   # FEEDBACK_SEVERITIES
    status = Column(String(16), nullable=False, default="open", server_default="open")         # FEEDBACK_STATUSES
    addressed_in_round_id = Column(UUID(as_uuid=True), ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True)
    addressed_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    addressed_at = Column(DateTime(timezone=True), nullable=True)
    resolved_by = Column(JSONB, nullable=True)
    comment_id = Column(UUID(as_uuid=True), ForeignKey("comments.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    author = relationship("User", foreign_keys=[author_id])
    addressed_by = relationship("User", foreign_keys=[addressed_by_id])
    round = relationship("IssueRound", foreign_keys=[round_id])
    addressed_in_round = relationship("IssueRound", foreign_keys=[addressed_in_round_id])
