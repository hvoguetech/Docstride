"""Release model for milestone-based issue organization."""

from sqlalchemy import Column, String, DateTime, Text, Enum, ForeignKey, UniqueConstraint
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

    # Constraints - unique release name per repository
    __table_args__ = (
        UniqueConstraint("repository_id", "name", name="uq_release_repository_name"),
    )

    def __repr__(self) -> str:
        return f"<Release(id={self.id}, name={self.name}, state={self.state})>"