"""How long an issue sat in each status: one row per stay (entered → left; ``left_at`` empty = still there).

Written by ``services.issue_status.set_status`` — the one place every status change goes through — so every
path (people, agents, the workflow, runs, syncs) is counted, whether or not it also writes a history event.
"""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base


class IssueStatusPeriod(Base):
    __tablename__ = "issue_status_periods"
    __table_args__ = (Index("ix_issue_status_periods_issue_entered", "issue_id", "entered_at"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False)
    status = Column(String(20), nullable=False)          # a status key, like issues.status
    entered_at = Column(DateTime(timezone=True), nullable=False)
    left_at = Column(DateTime(timezone=True), nullable=True)
    source = Column(String(16), nullable=True)           # person / agent / auto (who moved it in)
    set_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
