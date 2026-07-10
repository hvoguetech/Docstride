"""Session carryover — a per-issue running memory (atlas #198).

At handoff an agent writes a short carryover for the issue it worked (summary of what
changed / was decided / is still open, plus next steps). The latest carryover(s) for an
issue are surfaced into the next session's ``get_agent_context`` so a fresh session picks up
where the last left off. Informational only — NOT governed/verified, never enters
``assemble_context`` ranking (same boundary as the #196 session-start blocks).
"""

from sqlalchemy import Column, Text, DateTime, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base


class IssueCarryover(Base):
    __tablename__ = "issue_carryovers"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Denormalized repo scope (mirrors notes/mentions) for fast repo-scoped reads/cleanup.
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Provenance — the run this carryover was written from (best-effort) and the author.
    # SET NULL so pruning a run / offboarding a user never deletes the handoff note.
    run_id = Column(UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True)
    author_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    summary = Column(Text, nullable=False)      # what changed / decisions / open questions
    next_steps = Column(Text, nullable=True)     # what the next session should do

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    author = relationship("User", foreign_keys=[author_id])

    __table_args__ = (
        Index("ix_issue_carryovers_issue_created", "issue_id", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<IssueCarryover(id={self.id}, issue={self.issue_id})>"
