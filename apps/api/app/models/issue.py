"""Issue and related models."""

from sqlalchemy import Column, Date, String, DateTime, Text, Enum, ForeignKey, Integer, Boolean, Table, event
from sqlalchemy.dialects.postgresql import UUID, JSONB

from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid
import enum
from datetime import datetime, timezone

from ..core.database import Base


class IssueState(str, enum.Enum):
    """Issue state options."""
    OPEN = "open"
    CLOSED = "closed"


class IssuePriority(str, enum.Enum):
    """Issue priority options."""
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


# The richer board/agent status, stored as a plain lowercase VARCHAR (NOT a SQLAlchemy
# Enum). state (open/closed) is the canonical gate/ready-queue axis; status carries the
# in_progress/blocked distinction the board/dashboard need. VARCHAR (not Enum) because
# Enum(IssueState) persists the member NAME (uppercase) while every dashboard/board
# comparison is lowercase — see agent_trace.RUN_STATUSES for the same no-DB-enum precedent.
# "dev_done" = agent finished the code and handed off; NOT a close (state stays open,
# no AC-at-close gate). It is the Reviewer's / human's input queue — a human still
# closes the issue after review. Set via the agent-only /agent/mark-dev-done action.
# "waiting" = an agent asked a person a question on the issue and is waiting for the answer
# (agent work journal) — distinct from "blocked".
ISSUE_STATUSES = ("open", "in_progress", "dev_done", "closed", "blocked", "waiting")
# "ticket" = a support ticket promoted from intake (support_tickets) into tracked work.
ISSUE_TYPES = ("task", "bug", "feature", "epic", "chore", "ticket")


class LabelColor(str, enum.Enum):
    """Predefined label colors."""
    RED = "#EF4444"
    ORANGE = "#F59E0B"
    AMBER = "#F59E0B"
    YELLOW = "#EAB308"
    LIME = "#84CC16"
    GREEN = "#10B981"
    EMERALD = "#10B981"
    TEAL = "#14B8A6"
    CYAN = "#06B6D4"
    SKY = "#0EA5E9"
    BLUE = "#3B82F6"
    INDIGO = "#6366F1"
    VIOLET = "#8B5CF6"
    PURPLE = "#A855F7"
    FUCHSIA = "#D946EF"
    PINK = "#EC4899"
    ROSE = "#F43F5E"
    GRAY = "#64748B"


# Junction tables for many-to-many relationships
issue_label_table = Table(
    'issue_labels',
    Base.metadata,
    Column('issue_id', UUID(as_uuid=True), ForeignKey('issues.id', ondelete='CASCADE'), primary_key=True),
    Column('label_id', UUID(as_uuid=True), ForeignKey('labels.id', ondelete='CASCADE'), primary_key=True)
)

issue_assignee_table = Table(
    'issue_assignees',
    Base.metadata,
    Column('issue_id', UUID(as_uuid=True), ForeignKey('issues.id', ondelete='CASCADE'), primary_key=True),
    Column('assignee_id', UUID(as_uuid=True), ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
)

issue_group_table = Table(
    'issue_groups',
    Base.metadata,
    Column('issue_id', UUID(as_uuid=True), ForeignKey('issues.id', ondelete='CASCADE'), primary_key=True),
    Column('group_id', UUID(as_uuid=True), ForeignKey('groups.id', ondelete='CASCADE'), primary_key=True)
)


class Issue(Base):
    """Issue model for tracking bugs, features, tasks, etc."""

    __tablename__ = "issues"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    number = Column(
        Integer,
        nullable=False,
        index=True
    )
    title = Column(
        String(255),
        nullable=False,
        index=True
    )
    body = Column(
        Text,
        nullable=True
    )
    state = Column(
        Enum(IssueState),
        default=IssueState.OPEN,
        nullable=False,
        index=True
    )
    priority = Column(
        Enum(IssuePriority),
        default=IssuePriority.NORMAL,
        nullable=False,
        index=True
    )
    # Richer board status (open/in_progress/closed/blocked) — lowercase VARCHAR, kept
    # consistent with `state` on every write (state is the canonical open/closed axis).
    status = Column(
        String(20),
        default="open",
        nullable=False,
        index=True,
    )
    # Who last set the status (services/issue_status.py): "person" — someone picked it (status picker, board
    # drag); "agent" — an agent's own action; "auto" — moved by the workflow (a hand-off, send back, a run
    # ending, a sync). Null for issues whose status nobody has changed since this was added. A status a person
    # put the issue in that is one of the repository's custom statuses isn't overwritten by agent or auto moves.
    status_source = Column(String(10), nullable=True)
    status_set_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    status_set_at = Column(DateTime(timezone=True), nullable=True)
    status_note = Column(String(200), nullable=True)   # why it moved, for auto / agent moves ("Handed to alice for review")
    # Work type (task/bug/feature/epic/chore) — replaces the Dolt bead issue_type.
    type = Column(
        String(20),
        default="task",
        nullable=False,
        index=True,
    )
    author_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True
    )
    milestone_id = Column(
        UUID(as_uuid=True),
        ForeignKey("milestones.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    release_id = Column(
        UUID(as_uuid=True),
        ForeignKey("releases.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    # When this issue entered its current release's scope (set on attach). Compared to
    # Release.started_at for scope-creep reporting: an issue whose release_added_at is
    # AFTER the release started was added-after-start. NULL = seeded / pre-tracking.
    release_added_at = Column(
        DateTime(timezone=True),
        nullable=True
    )
    closed_at = Column(
        DateTime(timezone=True),
        nullable=True
    )
    # The day the issue is due (a calendar date, no time or zone) and its size in points. Both optional.
    due_date = Column(Date, nullable=True, index=True)
    estimate = Column(Integer, nullable=True)
    # External reference for mirrored items (e.g. a beads/Dolt bead id) — used for
    # idempotent sync into this table.
    external_ref = Column(
        String(128),
        nullable=True,
        index=True,
    )
    # How the issue was created: "agent" (via an X-API-Key / MCP call) or "human" (web JWT).
    # NULL on rows predating this column — treated as human.
    created_via = Column(
        String(16),
        nullable=True,
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Lock fields — an agent locks an issue while working it (mirrors Document locks).
    is_locked = Column(
        Boolean,
        default=False,
        nullable=False,
    )
    locked_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )
    locked_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )
    lock_reason = Column(
        String(500),
        nullable=True,
    )

    # Optimistic-concurrency version — bumped on each edit so a write based on a stale version can
    # be rejected 409 instead of silently clobbering a concurrent change (atlas #347).
    version = Column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )

    # Agent work journal (docs/agent-work-journal-plan.md): the issue's plan is versioned
    # (plan_version bumps on every re-plan) and creation_key makes agent-created issues idempotent
    # (unique per repository when set).
    plan_version = Column(Integer, nullable=False, default=0, server_default="0")
    plan_updated_at = Column(DateTime(timezone=True), nullable=True)
    plan_updated_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # Who wrote the current plan (person or agent) — set by a full (re)plan, not by step updates.
    plan_written_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    creation_key = Column(String(80), nullable=True)

    # Agent loop (docs/agent-loop-plan.md, step 1): the issue's track decides its phases; ``phases`` is
    # a per-issue override (a list of phase dicts) set by a person, or by a lead agent on subtasks.
    track_id = Column(UUID(as_uuid=True), ForeignKey("tracks.id", ondelete="SET NULL"), nullable=True, index=True)
    phases = Column(JSONB, nullable=True)

    # Relationships
    repository = relationship("Repository", backref="issues")
    # author_id and locked_by_id are both FKs to users -> disambiguate with foreign_keys
    author = relationship("User", foreign_keys=[author_id], backref="authored_issues")
    locked_by = relationship("User", foreign_keys=[locked_by_id])
    status_setter = relationship("User", foreign_keys=[status_set_by_id])

    @property
    def status_set_by(self):
        """Username of whoever last set the status (None when unknown or the platform did it)."""
        return self.status_setter.username if self.status_setter is not None else None
    milestone = relationship("Milestone", backref="issues")
    release = relationship("Release", backref="issues")

    # Many-to-many relationships
    labels = relationship("Label", secondary=issue_label_table, back_populates="issues")
    assignees = relationship("User", secondary=issue_assignee_table, backref="assigned_issues")
    groups = relationship("Group", secondary=issue_group_table, back_populates="issues")

    @property
    def identifier(self) -> str:
        """The issue's ID: the project's identifier and the number (DP-9); #9 if the project has none yet."""
        ident = getattr(self.repository, "identifier", None) if self.repository is not None else None
        return f"{ident}-{self.number}" if ident else f"#{self.number}"

    def __repr__(self) -> str:
        return f"<Issue(id={self.id}, number={self.number}, title={self.title})>"


@event.listens_for(Issue.state, "set")
def _stamp_closed_at(target, value, oldvalue, initiator):
    """Keep ``closed_at`` in step with ``state`` on every close/reopen path (the API, agents,
    automations, sync). Closing stamps the time unless one is already set (seed data and imports
    pass their own); reopening clears it."""
    closed = IssueState.CLOSED.value
    if value == closed and oldvalue != closed:
        if target.closed_at is None:
            target.closed_at = datetime.now(timezone.utc)
    elif value != closed and oldvalue == closed:
        target.closed_at = None


class Label(Base):
    """Label model for categorizing issues."""

    __tablename__ = "labels"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    name = Column(
        String(50),
        nullable=False,
        index=True
    )
    description = Column(
        Text,
        nullable=True
    )
    color = Column(
        String(7),  # Hex color code
        nullable=False,
        default=LabelColor.GRAY
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )

    # Relationships
    repository = relationship("Repository", backref="labels")
    issues = relationship("Issue", secondary=issue_label_table, back_populates="labels")

    def __repr__(self) -> str:
        return f"<Label(id={self.id}, name={self.name}, color={self.color})>"


class Milestone(Base):
    """Milestone model for grouping issues by delivery targets."""

    __tablename__ = "milestones"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )
    title = Column(
        String(255),
        nullable=False
    )
    description = Column(
        Text,
        nullable=True
    )
    state = Column(
        Enum(IssueState),
        default=IssueState.OPEN,
        nullable=False,
        index=True
    )
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    release_id = Column(
        UUID(as_uuid=True),
        ForeignKey("releases.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    # Start of the time box. Only meaningful when is_sprint is True; together with
    # due_date it defines a sprint's fixed start→end window (velocity/burndown inputs).
    start_date = Column(
        DateTime(timezone=True),
        nullable=True
    )
    due_date = Column(
        DateTime(timezone=True),
        nullable=True
    )
    # When True this milestone is a time-boxed sprint/iteration rather than a plain
    # delivery target. Lets sprints and milestones share one table until sprint-specific
    # metrics (velocity, burndown) justify their own model.
    is_sprint = Column(
        Boolean,
        default=False,
        nullable=False,
        server_default="false",
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # External reference for mirrored milestones (e.g. an epic bead id) — idempotent sync key.
    external_ref = Column(
        String(128),
        nullable=True,
        index=True,
    )

    # Relationships
    repository = relationship("Repository", backref="milestones")
    workspace = relationship("Workspace", backref="milestones")
    release = relationship("Release", backref="milestones")

    def __repr__(self) -> str:
        return f"<Milestone(id={self.id}, title={self.title}, state={self.state})>"


class Comment(Base):
    """Comment model for issue discussions."""

    __tablename__ = "comments"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    # The round this happened in (docs/agent-loop-plan.md, step 2); set on insert by services/rounds.
    round_id = Column(UUID(as_uuid=True), ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True, index=True)
    author_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True
    )
    body = Column(
        Text,
        nullable=False
    )
    # Agent work journal: comment | progress | question | answer. Progress updates, questions and
    # answers live in the same thread as conversation; the issue page groups them.
    kind = Column(String(16), nullable=False, default="comment", server_default="comment")
    # progress: {step_id, run_id, percent, client_key}; question: {options, allow_other,
    # answered_by_comment_id, notify}; answer: {question_id, choice}; any: {step_id} for step comments.
    meta = Column(JSONB, nullable=True)
    # Feedback an agent has dealt with (C): who marked it addressed, and when.
    addressed_at = Column(DateTime(timezone=True), nullable=True)
    addressed_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # A reply: the top-level comment it answers (replies are one level deep; deleting the comment deletes them).
    parent_id = Column(UUID(as_uuid=True), ForeignKey("comments.id", ondelete="CASCADE"), nullable=True, index=True)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    issue = relationship("Issue", backref="comments")
    author = relationship("User", foreign_keys=[author_id], backref="comments")

    def __repr__(self) -> str:
        return f"<Comment(id={self.id}, issue_id={self.issue_id}, author_id={self.author_id})>"