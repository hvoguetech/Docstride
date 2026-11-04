"""An issue's plan: ordered steps an agent (or person) works through (agent work journal, part A).

Re-planning replaces the step list; steps whose title is unchanged keep their id and status, so
progress isn't lost. ``Issue.plan_version`` bumps on every re-plan (optimistic concurrency)."""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..core.database import Base

PLAN_STEP_STATUSES = ("pending", "doing", "done", "skipped")


class IssuePlanStep(Base):
    __tablename__ = "issue_plan_steps"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True)
    # The round this happened in (docs/agent-loop-plan.md, step 2); set on insert by services/rounds.
    round_id = Column(UUID(as_uuid=True), ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True, index=True)
    position = Column(Integer, nullable=False, default=0)
    title = Column(String(300), nullable=False)
    detail = Column(Text, nullable=True)
    status = Column(String(16), nullable=False, default="pending", server_default="pending")
    updated_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
