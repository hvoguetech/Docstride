"""Group model for hierarchical issue organization."""

from sqlalchemy import Column, String, DateTime, Text, Enum, ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID
from .ltree_type import LTREE
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid
import enum

from ..core.database import Base


class GroupState(str, enum.Enum):
    """Group state options."""
    OPEN = "open"
    CLOSED = "closed"


class Group(Base):
    """Group model for organizing issues into epics, features, etc."""

    __tablename__ = "groups"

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
    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("groups.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )
    name = Column(
        String(255),
        nullable=False
    )
    description = Column(
        Text,
        nullable=True
    )
    kind = Column(
        String(50),  # e.g., "epic", "feature", "theme" - free-form
        nullable=True
    )
    color = Column(
        String(7),  # Hex color code
        nullable=True
    )
    state = Column(
        Enum(GroupState),
        default=GroupState.OPEN,
        nullable=False,
        index=True
    )
    position = Column(
        Integer,
        nullable=False,
        default=0
    )
    path = Column(
        LTREE,
        nullable=False,
        index=True  # For fast subtree queries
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
    repository = relationship("Repository", backref="groups")
    parent = relationship("Group", remote_side=[id], backref="children")

    # Many-to-many with issues (defined in issue.py to avoid circular imports)

    def __repr__(self) -> str:
        return f"<Group(id={self.id}, name={self.name}, path={self.path})>"


# Add the relationship after Issue is imported
def _configure_group_relationships():
    """Configure Group relationships after all models are loaded."""
    from .issue import issue_group_table
    Group.issues = relationship("Issue", secondary=issue_group_table, back_populates="groups")