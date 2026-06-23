"""Agent trace models — capture the full execution of every agent run.

An :class:`AgentRun` is one agent session bound to the bead/issue it worked.
An :class:`AgentTraceEvent` is one ordered step in that run (a message, a
thinking block, a tool call/result, an error, a sub-agent spawn, or a context
snapshot). Large payloads (full Bash stdout, file contents, raw transcript,
context snapshots) live in MinIO keyed by ``blob_key`` / ``raw_transcript_key``;
Postgres keeps the structured, queryable fields plus a truncated inline preview.
"""

from sqlalchemy import (
    Column,
    String,
    Text,
    DateTime,
    ForeignKey,
    Integer,
    Boolean,
    Numeric,
    Index,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# Allowed values kept as plain strings (no DB enums) so create_all on a fresh
# dev DB stays migration-free; values are validated at the API layer.
RUN_STATUSES = ("running", "completed", "failed", "aborted")
EVENT_TYPES = (
    "message",
    "thinking",
    "tool_use",
    "tool_result",
    "error",
    "subagent",
    "context_snapshot",
)


class AgentRun(Base):
    """One agent session, correlated to the bead/issue it worked."""

    __tablename__ = "agent_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)

    # Correlation: a run may map to a Postgres issue and/or a Dolt bead (by external ref).
    issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    bead_external_ref = Column(String(255), nullable=True, index=True)

    # Who/what ran.
    agent_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    agent_name = Column(String(255), nullable=True)  # free-form label (e.g. "web-user", "claude-code")
    model = Column(String(255), nullable=True)
    session_id = Column(String(255), nullable=True, index=True)

    # Execution environment.
    git_branch = Column(String(255), nullable=True)
    git_commit = Column(String(64), nullable=True)
    cwd = Column(String(1024), nullable=True)

    # Dolt versioning correlation (nhi.15.3): the Dolt HEAD commit hash captured when
    # this run claimed/bound its bead. Diffing two runs' snapshots with
    # dolt_diff(from, to, 'issues') reveals how the spec/ACs changed between attempts
    # — the "did the ground move under the agent?" signal. Nullable & best-effort:
    # Dolt may be embedded/unavailable, so capture never fails the claim.
    dolt_snapshot = Column(String(64), nullable=True)

    # Postgres staleness/churn anchor (P4): the DocumentRevision the run's linked spec was
    # at when this run claimed/bound its bead. Staleness = this != Document.current_revision_id;
    # churn = diff two runs' revisions' content_text. Replaces dolt_snapshot (deprecated,
    # no longer populated).
    spec_revision_id = Column(
        UUID(as_uuid=True),
        ForeignKey("document_revisions.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Lifecycle.
    status = Column(String(32), nullable=False, default="running", index=True)
    started_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    ended_at = Column(DateTime(timezone=True), nullable=True)

    # Rollups / outcome.
    total_tokens = Column(Integer, nullable=False, default=0)
    total_cost = Column(Numeric(12, 4), nullable=True)  # USD
    outcome = Column(Text, nullable=True)  # bead close reason / final summary

    # Large blob: raw transcript JSONL in MinIO.
    raw_transcript_key = Column(String(500), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # Relationships
    issue = relationship("Issue", backref="agent_runs")
    agent_user = relationship("User", backref="agent_runs")
    events = relationship(
        "AgentTraceEvent",
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="AgentTraceEvent.seq",
    )

    def __repr__(self) -> str:
        return f"<AgentRun(id={self.id}, status={self.status}, bead={self.bead_external_ref})>"


class AgentTraceEvent(Base):
    """One ordered step in an agent run; append-only."""

    __tablename__ = "agent_trace_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    run_id = Column(
        UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    seq = Column(Integer, nullable=False)  # monotonic order within the run

    # Sub-agent nesting: an event (e.g. a "subagent" spawn) parents a sub-timeline.
    parent_event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("agent_trace_events.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    type = Column(String(32), nullable=False)  # one of EVENT_TYPES
    role = Column(String(32), nullable=True)  # user | assistant | system | tool
    tool_name = Column(String(255), nullable=True, index=True)

    # Structured, queryable payload kept in Postgres; full/large payloads in MinIO.
    payload = Column(JSONB, nullable=True)
    preview = Column(Text, nullable=True)  # truncated inline preview of the blob
    blob_key = Column(String(500), nullable=True)  # MinIO key for the full payload

    tokens = Column(Integer, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)  # when the step occurred
    duration_ms = Column(Integer, nullable=True)
    is_error = Column(Boolean, nullable=False, default=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    run = relationship("AgentRun", back_populates="events")
    parent = relationship(
        "AgentTraceEvent",
        remote_side=[id],
        backref="children",
    )

    __table_args__ = (
        Index("ix_agent_trace_events_run_seq", "run_id", "seq"),
        Index("ix_agent_trace_events_run_error", "run_id", "is_error"),
    )

    def __repr__(self) -> str:
        return f"<AgentTraceEvent(id={self.id}, run_id={self.run_id}, seq={self.seq}, type={self.type})>"


class RunBead(Base):
    """Link between an AgentRun and a bead/issue it worked. A single session (one
    run) may touch multiple beads, so this is a many-rows-per-run link table —
    the run's primary bead is also denormalized onto AgentRun.issue_id /
    bead_external_ref for convenience."""

    __tablename__ = "run_beads"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    run_id = Column(
        UUID(as_uuid=True),
        ForeignKey("agent_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    bead_external_ref = Column(String(255), nullable=True, index=True)
    claimed_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    run = relationship("AgentRun", backref="bead_links")
    issue = relationship("Issue")

    __table_args__ = (
        # Idempotent binding: one link per (run, issue).
        Index("ix_run_beads_run_issue", "run_id", "issue_id"),
    )

    def __repr__(self) -> str:
        return f"<RunBead(run_id={self.run_id}, issue_id={self.issue_id}, bead={self.bead_external_ref})>"


class AgentEventAnnotation(Base):
    """A human 'why' note attached to a single trace event (nhi.10).

    During deep debugging an operator pins prose onto a specific step in a run's
    timeline ("this is where it went wrong — the agent re-read the wrong file").
    One event can carry many annotations from different authors; deleting the
    event (and thus its run) cascades these away.
    """

    __tablename__ = "agent_event_annotations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("agent_trace_events.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    author_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    body = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    event = relationship("AgentTraceEvent", backref="annotations")
    author = relationship("User")

    def __repr__(self) -> str:
        return f"<AgentEventAnnotation(id={self.id}, event_id={self.event_id})>"
