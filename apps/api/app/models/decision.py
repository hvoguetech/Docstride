"""Decision — the unified governance record (Governance surface + decision capture).

One row per point where an agent surfaced options / a proposal / a question and a human's
selection (or verdict) was — or should be — recorded. It unifies four previously-disjoint
sources under one primitive ("a human decision over agent-surfaced options, which becomes
reusable context"):

  * ``askuserquestion`` — an in-session Claude Code ``AskUserQuestion`` (options shown + the
    choice made, captured losslessly from the transcript's ``toolUseResult``).
  * ``spec_mcq``        — a spec clarifying MCQ (:class:`SpecQuestion`) answered in the builder.
  * ``proposal``        — an AI-PM :class:`Proposal` (agent proposes → human decides).
  * ``steer``           — a recurring human course-correction promoted to a standing decision.

Forward-only: rows are written as decisions happen — there is deliberately no backfill of old
transcripts. This is the substrate the unified Governance surface reads (repo digest + per-run
panel) and the signal directions-reuse mines. Allowlisted + ``create_all``-friendly, no DB enum —
matching the ``proposals`` / ``agent_trace`` convention so a fresh dev DB stays migration-free.
"""

import uuid

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from ..core.database import Base

# Where a decision came from (validated at the API/service layer; no DB enum).
DECISION_SOURCES = ("askuserquestion", "spec_mcq", "proposal", "steer")

# ``decided`` — a human (or, for a captured MCQ, the human in-session) has chosen.
# ``pending`` — awaiting a human decision (e.g. an undecided proposal).
# ``superseded`` — replaced by a later decision on the same subject.
DECISION_STATUSES = ("pending", "decided", "superseded")


class Decision(Base):
    """A governed decision: the options an agent surfaced + the choice a human made."""

    __tablename__ = "decisions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    # Tenant scoping (mirrors proposals); nullable so a workspace-level decision need not name a
    # repo. Repo/workspace are how the Governance digest is scoped.
    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    # The session this decision was made in (for the per-run Decisions panel). SET NULL so a
    # purged run doesn't cascade-delete the decision record.
    run_id = Column(
        UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )

    source = Column(String(24), nullable=False, index=True)   # one of DECISION_SOURCES
    # Origin row id in the source system (AskUserQuestion tool_use_id / Proposal.id /
    # SpecQuestion.id / trace event id). Makes dual-writes idempotent (see the unique constraint)
    # and preserves traceability back to the source.
    source_ref = Column(String(255), nullable=True, index=True)

    header = Column(String(255), nullable=True)               # short label (AskUserQuestion header)
    prompt = Column(Text, nullable=False)                     # the question / proposal shown

    # The options presented: ``[{"label", "description", "preview"}]``. Null/empty for a
    # free-form decision (e.g. a promoted steer) that had no discrete choices.
    options = Column(JSONB, nullable=True)
    multi_select = Column(Boolean, nullable=False, server_default="false", default=False)

    # What was chosen: ``{"labels": [...], "other": "<free text>", "notes": "..."}``. Kept
    # structured (not prose) so multi-select and "Other" free-text survive losslessly — the exact
    # gap in the old transcript capture. Null while ``status == "pending"``.
    chosen = Column(JSONB, nullable=True)

    rationale = Column(Text, nullable=True)                   # agent rationale / decision note
    status = Column(String(16), nullable=False, default="decided", index=True)  # DECISION_STATUSES

    decided_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    repository = relationship("Repository")
    workspace = relationship("Workspace")
    run = relationship("AgentRun")

    __table_args__ = (
        # Idempotent capture/dual-write: one decision per (source, origin id). Postgres treats
        # NULLs as distinct, so rows with no source_ref (rare — manual/steer) never collide.
        UniqueConstraint("source", "source_ref", name="uq_decisions_source_ref"),
        Index("ix_decisions_repo_status", "repository_id", "status"),
        Index("ix_decisions_run", "run_id"),
    )

    def __repr__(self) -> str:
        return f"<Decision(id={self.id}, source={self.source}, status={self.status})>"
