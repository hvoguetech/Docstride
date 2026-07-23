"""Run plan — working-memory task plan for an issue (atlas #259).

The agent's live plan/todo as a first-class, queryable object (not just transcript text): an
ordered list of steps, each ``todo | doing | done``. One plan per issue, replaced in place as the
agent (re)plans; surfaced into ``get_agent_context`` so a fresh session picks up the current plan.
Informational working state — like carryover, it never enters ``assemble_context`` ranking.
"""

from sqlalchemy import Column, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

STEP_STATUSES = ("todo", "doing", "done")


class RunPlan(Base):
    __tablename__ = "run_plans"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True)
    repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True)
    # The run that last wrote this plan (best-effort provenance). SET NULL on prune.
    run_id = Column(UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True)
    updated_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    # [{ "text": str, "status": "todo|doing|done" }, ...] in display order.
    steps = Column(JSONB, nullable=False, default=list, server_default="[]")

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    updated_by = relationship("User", foreign_keys=[updated_by_id])

    __table_args__ = (
        UniqueConstraint("issue_id", name="uq_run_plan_issue"),   # one plan per issue
    )

    def __repr__(self) -> str:
        n = len(self.steps or [])
        return f"<RunPlan(issue={self.issue_id}, steps={n})>"
