"""Tech Stack Profile — the palette of providers/services a team runs on.

Two altitudes (docs/architecture-artifact-plan.md §6.2):
  - a **workspace-level** profile is the shared default palette across all repos;
  - a **repo-level** override may add to / exclude from the workspace default.

One row is scoped to EITHER a workspace OR a repository (never both). The
``data`` JSON holds:
  - workspace scope:  a profile *fragment*  ``{"providers": {...}, "capabilities": {...}}``
  - repo scope:       ``{"add": <fragment>, "exclude": <fragment>}``

Resolution (workspace ∪ repo.add − repo.exclude) lives in services/tech_stack.py.
Mirrors WorkspaceLLMConfig: per-workspace config, editable in Settings.
"""

from sqlalchemy import Column, DateTime, ForeignKey, CheckConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
import uuid

from ..core.database import Base


class TechStackProfile(Base):
    """A workspace-default or repo-override slice of the tech-stack palette."""

    __tablename__ = "tech_stack_profiles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    # Exactly one of the two is set (enforced by the check constraint below).
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    data = Column(JSONB, nullable=False, default=dict, server_default="{}")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    __table_args__ = (
        # A row belongs to exactly one scope.
        CheckConstraint(
            "(workspace_id IS NOT NULL) <> (repository_id IS NOT NULL)",
            name="one_scope",
        ),
        # One profile per workspace, one override per repo (NULLs stay distinct in PG).
        UniqueConstraint("workspace_id", name="uq_tech_stack_profiles_workspace"),
        UniqueConstraint("repository_id", name="uq_tech_stack_profiles_repository"),
    )

    def __repr__(self) -> str:
        scope = f"workspace={self.workspace_id}" if self.workspace_id else f"repo={self.repository_id}"
        return f"<TechStackProfile({scope})>"
