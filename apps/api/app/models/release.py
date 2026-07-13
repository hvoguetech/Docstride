"""Release model for milestone-based issue organization."""

from sqlalchemy import Column, String, DateTime, Text, Enum, ForeignKey, UniqueConstraint, Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid
import enum

from ..core.database import Base


class ReleaseState(str, enum.Enum):
    """Release state options."""
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    RELEASED = "released"
    CANCELLED = "cancelled"


class Release(Base):
    """Release model for organizing issues by shipping targets."""

    __tablename__ = "releases"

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
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    name = Column(
        String(100),
        nullable=False,
        index=True
    )
    description = Column(
        Text,
        nullable=True
    )
    state = Column(
        Enum(ReleaseState),
        default=ReleaseState.PLANNED,
        nullable=False,
        index=True
    )
    target_date = Column(
        DateTime(timezone=True),
        nullable=True
    )
    released_at = Column(
        DateTime(timezone=True),
        nullable=True
    )
    # Release Owner — the human accountable for this release. Assigning/changing it is
    # human-only (accountability). Nullable so legacy releases and agent-created ones
    # can be adopted by a human later.
    owner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # When the release "started" — the baseline for scope-creep reporting. Set when the
    # release enters IN_PROGRESS or on its first scope-lock, whichever comes first. Issues
    # attached after this point are reported as added-after-start.
    started_at = Column(
        DateTime(timezone=True),
        nullable=True
    )
    # Scope lock: while True, the set of issues in the release is frozen — add/remove is
    # rejected until the release is opened. Lock/open transitions are recorded in
    # release_events for reporting.
    scope_locked = Column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )
    scope_locked_at = Column(
        DateTime(timezone=True),
        nullable=True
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

    # Relationships
    repository = relationship("Repository", backref="releases")
    workspace = relationship("Workspace", backref="releases")
    owner = relationship("User", foreign_keys=[owner_id])
    events = relationship(
        "ReleaseEvent",
        back_populates="release",
        cascade="all, delete-orphan",
        order_by="ReleaseEvent.created_at",
    )

    # Constraints - unique release name per repository
    __table_args__ = (
        UniqueConstraint("repository_id", "name", name="uq_release_repository_name"),
    )

    def __repr__(self) -> str:
        return f"<Release(id={self.id}, name={self.name}, state={self.state})>"


class ReleaseEvent(Base):
    """Audit trail of release-level lifecycle events — scope lock/open and start.

    Release-scoped (not issue-scoped, so it doesn't live in issue_events): each row is
    one recorded transition (event_type ∈ locked | opened | started) with the acting
    user and an optional note. Read for release reports (who locked/opened scope, when).
    """

    __tablename__ = "release_events"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    release_id = Column(
        UUID(as_uuid=True),
        ForeignKey("releases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event_type = Column(String(20), nullable=False, index=True)  # locked | opened | started
    actor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    note = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )

    release = relationship("Release", back_populates="events")
    actor = relationship("User", foreign_keys=[actor_id])

    def __repr__(self) -> str:
        return f"<ReleaseEvent(release_id={self.release_id}, type={self.event_type})>"