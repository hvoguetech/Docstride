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
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func, text
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# Allowed values kept as plain strings (no DB enums) so create_all on a fresh
# dev DB stays migration-free; values are validated at the API layer.
# "waiting" = paused awaiting a human decision (e.g. after report_blocker); excluded from
# the staleness reaper and resumed to "running" on the next heartbeat/telemetry event.
RUN_STATUSES = ("running", "waiting", "completed", "failed", "aborted", "stale")
EVENT_TYPES = (
    "message",
    "thinking",
    "tool_use",
    "tool_result",
    "error",
    "subagent",
    "context_snapshot",
)
# Sub-classification for human-authored ``message`` events — the directions a person
# gives the agent during a run. Lets analytics/retrieval separate the opening ask
# (``kickoff``) from mid-run course-corrections (``steer``) and ESC interrupts
# (``interrupt``) without string-matching. NULL for every non-user-message event.
# Plain strings (no DB enum) — validated at the ingest/API layer, so create_all on a
# fresh dev DB stays migration-free, matching EVENT_TYPES / RUN_STATUSES.
MESSAGE_SUBTYPES = ("kickoff", "steer", "interrupt")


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

    # Denormalized tenant dims (stamped at bind time) so analytics slices without the
    # Issue -> Repository join. Nullable: pre-existing runs and unbound runs have neither.
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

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

    # Provenance: where the session came from + client/agent versions (set by the hook).
    session_source = Column(String(32), nullable=True)  # claude_cli | mcp | web | automation
    client_version = Column(String(64), nullable=True)
    agent_version = Column(String(64), nullable=True)

    # Execution environment.
    git_branch = Column(String(255), nullable=True)
    git_commit = Column(String(64), nullable=True)
    cwd = Column(String(1024), nullable=True)

    # Runtime dispatch (Agents control plane, atlas #259). ``runtime`` names the RunEngine
    # adapter that executes this run (coding_agent | spec_agent | langgraph — see
    # services/run_engine); NULL on legacy/hook-captured runs. ``engine_input`` is the
    # engine-specific kickoff payload persisted at launch so the worker can rehydrate the
    # whole run from ``run_id`` alone (Inngest-clean: thin task payload = run_id only). No
    # secrets belong here — creds resolve at execution time from the workspace, not the row.
    runtime = Column(String(20), nullable=True)
    engine_input = Column(JSONB, nullable=True)

    # Staleness/churn anchor: the DocumentRevision the run's linked spec was at when this
    # run claimed/bound its bead. Staleness = this != Document.current_revision_id; churn =
    # diff two runs' revisions' content_text. (Replaced the former Dolt-HEAD dolt_snapshot,
    # now dropped — see sql/manual/2026-06-26_drop_agentrun_dolt_snapshot.sql.)
    spec_revision_id = Column(
        UUID(as_uuid=True),
        ForeignKey("document_revisions.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Lifecycle.
    status = Column(String(32), nullable=False, default="running", index=True)
    started_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    ended_at = Column(DateTime(timezone=True), nullable=True)
    # Liveness anchor: bumped by heartbeats and telemetry events. The reaper flips a
    # "running" run to "stale" when now - last_seen > RUN_HEARTBEAT_TIMEOUT_SECS.
    last_seen = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    # Rollups / outcome.
    total_tokens = Column(Integer, nullable=False, default=0)
    total_cost = Column(Numeric(12, 4), nullable=True)  # USD
    outcome = Column(Text, nullable=True)  # bead close reason / final summary
    # First-class STRUCTURED per-run output (atlas #536) — what a downstream pipeline node consumes
    # via data-flow (e.g. an agent_task node's JSON answer). Distinct from `outcome` (a human summary).
    output_data = Column(JSONB, nullable=True)

    # Cost-split rollups (summed from the events' usage split). When present, cost can be
    # computed exactly from per-type rates; cost_is_exact records whether it was.
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    cache_read_tokens = Column(Integer, nullable=True)
    cache_creation_tokens = Column(Integer, nullable=True)
    cost_is_exact = Column(Boolean, nullable=False, server_default="false", default=False)

    # Outcome signal (denormalized counts for fast filtering/analytics).
    error_count = Column(Integer, nullable=True)
    tool_call_count = Column(Integer, nullable=True)
    turn_count = Column(Integer, nullable=True)
    subagent_count = Column(Integer, nullable=True)
    spec_stale_at_close = Column(Boolean, nullable=True)  # spec_revision_id != Document.current_revision_id at close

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
    # For human `message` events only: kickoff | steer | interrupt (MESSAGE_SUBTYPES).
    # NULL for assistant/tool/system events. Classified at ingest (live + transcript).
    message_subtype = Column(String(16), nullable=True)
    tool_name = Column(String(255), nullable=True, index=True)

    # Structured, queryable payload kept in Postgres; full/large payloads in MinIO.
    payload = Column(JSONB, nullable=True)
    preview = Column(Text, nullable=True)  # truncated inline preview of the blob
    blob_key = Column(String(500), nullable=True)  # MinIO key for the full payload

    tokens = Column(Integer, nullable=True)  # sum of the split below, kept for back-compat
    # Token split (from the transcript's usage block) — enables cache-hit % and exact cost.
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    cache_read_tokens = Column(Integer, nullable=True)
    cache_creation_tokens = Column(Integer, nullable=True)

    started_at = Column(DateTime(timezone=True), nullable=True)  # when the step occurred
    ended_at = Column(DateTime(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    queued_ms = Column(Integer, nullable=True)  # wait before execution, where known

    is_error = Column(Boolean, nullable=False, default=False)
    # Error taxonomy (populated from tool_result classification — extends is_error).
    error_type = Column(String(32), nullable=True)  # tool_error|timeout|permission|nonzero_exit|parse
    error_code = Column(String(64), nullable=True)
    error_message_key = Column(String(500), nullable=True)  # blob key for a long error body
    tool_exit_code = Column(Integer, nullable=True)

    # Retry chain.
    attempt_number = Column(Integer, nullable=True)
    retry_of_event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("agent_trace_events.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Turn grouping: the assistant reasoning cycle this event belongs to.
    turn_index = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    run = relationship("AgentRun", back_populates="events")
    parent = relationship(
        "AgentTraceEvent",
        remote_side=[id],
        foreign_keys=[parent_event_id],
        backref="children",
    )

    __table_args__ = (
        # seq is monotonic per run; concurrent/retried hook POSTs must never collide on
        # (run_id, seq). Allocation is serialized per-run (FOR UPDATE on the run row in
        # the ingest paths); this UNIQUE is the hard backstop. Its implicit index also
        # serves the run-timeline ordering query (replaces the old non-unique
        # ix_agent_trace_events_run_seq).
        UniqueConstraint("run_id", "seq", name="uq_agent_trace_events_run_seq"),
        Index("ix_agent_trace_events_run_error", "run_id", "is_error"),
        # Partial index for the message-subtype telemetry query (migration 0032).
        Index(
            "ix_agent_trace_events_message_subtype", "run_id", "message_subtype",
            postgresql_where=text("message_subtype IS NOT NULL"),
        ),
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


class ModelPrice(Base):
    """Per-model USD pricing to convert AgentRun.total_tokens -> total_cost (nhi.8 / Atlas
    Stream D). Operator-editable; one row per model key (unique). Cost is APPROXIMATE —
    total_tokens is undifferentiated (input+output+cache summed), so the cost service applies
    ``blended_per_1k`` rather than separate input/output rates. A ``'default'`` row is the
    fallback for models with no exact match. New table — created by create_all; seeded +
    used to backfill via sql/manual."""

    __tablename__ = "model_prices"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    model = Column(String(255), nullable=False, unique=True, index=True)
    input_per_1k = Column(Numeric(12, 6), nullable=True)
    output_per_1k = Column(Numeric(12, 6), nullable=True)
    cache_read_per_1k = Column(Numeric(12, 6), nullable=True)
    cache_write_per_1k = Column(Numeric(12, 6), nullable=True)
    blended_per_1k = Column(Numeric(12, 6), nullable=True)  # for undifferentiated total_tokens
    effective_from = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<ModelPrice(model={self.model}, blended_per_1k={self.blended_per_1k})>"
