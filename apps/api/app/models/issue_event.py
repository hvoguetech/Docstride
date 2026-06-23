"""Issue activity/event log — the Postgres home for what the Dolt ``events`` table
recorded (services/beads.emit_event).

One row per activity event (created / claimed / closed / status_changed / assigned /
blocker_reported / run_started / run_completed / ...). Written in the same transaction
as the action it describes, so an event never outlives a rolled-back action.

Shape vs. the old Dolt ``events`` table (reconciled in the P1 audit):
  - Dolt had a single ``actor`` string; here it is split into ``actor_id`` (FK users,
    when the actor is a known user) + ``actor_name`` (the raw string, e.g. 'platform').
  - Dolt's discrete ``old_value`` / ``new_value`` / ``comment`` are folded into ``payload``
    (JSONB) so the table stays generic; the activity readers pull them back out.
  - ``issue_id`` is NULLABLE so an event for a bead with no Postgres mirror is still logged
    (``bead_external_ref`` preserves the raw bead id). ``repository_id`` is new (Dolt had none).
"""

import uuid

from sqlalchemy import (
    Column,
    String,
    DateTime,
    ForeignKey,
    Index,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func

from ..core.database import Base


class IssueEvent(Base):
    """An activity-log entry for an issue (or an as-yet-unmirrored bead)."""

    __tablename__ = "issue_events"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        nullable=True,
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=True,
    )
    event_type = Column(String(64), nullable=False)
    actor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )
    actor_name = Column(String(255), nullable=True)
    # Raw bead id this event was emitted against (preserves the Dolt events.issue_id
    # string when no Postgres Issue could be resolved).
    bead_external_ref = Column(String(128), nullable=True, index=True)
    # {old_value, new_value, comment, ...} — the Dolt discrete columns, folded in.
    payload = Column(JSONB, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Composite indexes for the two activity-log access patterns (by issue / by repo,
    # newest-first). Names match sql/manual/2026-06-23_add_issue_events.sql.
    __table_args__ = (
        Index("ix_issue_events_issue_created", "issue_id", "created_at"),
        Index("ix_issue_events_repo_created", "repository_id", "created_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<IssueEvent(event_type={self.event_type}, issue_id={self.issue_id}, "
            f"actor={self.actor_name})>"
        )
