"""Repository model."""

from sqlalchemy import Column, String, DateTime, Text, Enum, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid
import enum

from ..core.database import Base


class RepositoryVisibility(str, enum.Enum):
    """Repository visibility options."""
    PUBLIC = "public"
    PRIVATE = "private"


class Repository(Base):
    """Repository model for project organization."""

    __tablename__ = "repositories"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    owner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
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
    visibility = Column(
        Enum(RepositoryVisibility),
        default=RepositoryVisibility.PRIVATE,
        nullable=False,
        index=True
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

    # Workspace association (nullable for backward compatibility)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    # GitHub integration (read-only link, not sync)
    github_owner = Column(
        String(100),
        nullable=True
    )
    github_repo = Column(
        String(100),
        nullable=True
    )
    github_url = Column(
        String(500),
        nullable=True
    )
    github_default_branch = Column(
        String(100),
        nullable=True,
        default="main"
    )

    # Relationships
    owner = relationship("User", backref="repositories")
    workspace = relationship("Workspace", backref="repositories")

    # Constraints
    __table_args__ = (
        UniqueConstraint("owner_id", "name", name="uq_repository_owner_name"),
    )

    def __repr__(self) -> str:
        return f"<Repository(id={self.id}, name={self.name}, owner_id={self.owner_id})>"