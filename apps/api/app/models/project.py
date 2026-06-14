"""Project models for Kanban boards."""

from sqlalchemy import Column, String, DateTime, Text, Enum, ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship, backref
import uuid
import enum

from ..core.database import Base


class ProjectState(str, enum.Enum):
    """Project state options."""
    OPEN = "open"
    CLOSED = "closed"


class Project(Base):
    """Project model for Kanban board organization."""

    __tablename__ = "projects"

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
        String(255),
        nullable=False
    )
    description = Column(
        Text,
        nullable=True
    )
    state = Column(
        Enum(ProjectState),
        default=ProjectState.OPEN,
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

    # Relationships
    repository = relationship("Repository", backref="projects")
    workspace = relationship("Workspace", backref="projects")

    def __repr__(self) -> str:
        return f"<Project(id={self.id}, name={self.name}, state={self.state})>"


class ProjectColumn(Base):
    """Project column model for Kanban organization."""

    __tablename__ = "project_columns"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    project_id = Column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    name = Column(
        String(100),
        nullable=False
    )
    position = Column(
        Integer,
        nullable=False,
        default=0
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
    project = relationship("Project", backref=backref("columns", cascade="all, delete-orphan", passive_deletes=True))

    def __repr__(self) -> str:
        return f"<ProjectColumn(id={self.id}, name={self.name}, position={self.position})>"


class ProjectCard(Base):
    """Project card model for Kanban items."""

    __tablename__ = "project_cards"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    column_id = Column(
        UUID(as_uuid=True),
        ForeignKey("project_columns.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        nullable=True,  # Can be a note card without an issue
        index=True
    )
    note = Column(
        Text,
        nullable=True  # Either has an issue_id or a note, not both
    )
    position = Column(
        Integer,
        nullable=False,
        default=0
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
    column = relationship("ProjectColumn", backref=backref("cards", cascade="all, delete-orphan", passive_deletes=True))
    issue = relationship("Issue", backref="project_cards")

    def __repr__(self) -> str:
        return f"<ProjectCard(id={self.id}, column_id={self.column_id}, position={self.position})>"