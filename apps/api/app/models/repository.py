"""Repository model."""

from sqlalchemy import Column, String, DateTime, Text, Enum, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, ARRAY
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid
import enum

from ..core.database import Base


class RepositoryVisibility(str, enum.Enum):
    """Repository visibility options."""
    PUBLIC = "public"
    PRIVATE = "private"


# Project stack (language/framework). Drives code-gen scaffolding: the orchestrator seeds a new
# project's working tree from the prebuilt template for this stack before the coding agent runs
# (see orchestrator/src/runner.ts). NULL = no scaffold (start from an empty/existing tree).
PROJECT_TYPES = ("python", "nextjs", "java-spring-boot")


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

    # Project stack (one of PROJECT_TYPES) — the language/framework this project is built in.
    # Drives code-gen scaffolding from a prebuilt per-stack template; NULL = no scaffold.
    project_type = Column(
        String(40),
        nullable=True
    )

    # Workspace association (nullable for backward compatibility)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    # The track (docs/agent-loop-plan.md) this repo's issues inherit; NULL = the workspace default.
    default_track_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tracks.id", ondelete="SET NULL"),
        nullable=True,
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

    # CI/CD quality-gate config (c6g.2, plan §5 / §7.3). Only stages listed in
    # required_ci_stages gate the issue/release transition; the rest are
    # informational. ci_gate_mode (one of CI_GATE_MODES) overrides the workspace
    # default; NULL ⇒ inherit the workspace, then fall back to 'annotate'. See
    # resolve_ci_gate_mode() / resolve_required_ci_stages() in models/ci.py.
    required_ci_stages = Column(
        ARRAY(String(32)),
        nullable=True
    )
    ci_gate_mode = Column(
        String(16),
        nullable=True
    )
    # Shared secret for verifying inbound POST /api/ci/runs HMAC signatures
    # (plan §6), mirroring workspace.agent_webhook_secret. NULL ⇒ CI ingest not
    # yet provisioned for this repo.
    ci_ingest_secret = Column(
        String(200),
        nullable=True
    )

    # The short key in front of this project's issue numbers (DP-9), like Linear's team key. 2–6 capital letters
    # and digits; unique per workspace (or per owner for personal projects). See services/repo_identifier.py.
    identifier = Column(String(6), nullable=True, index=True)

    # Relationships
    owner = relationship("User", backref="repositories")
    workspace = relationship("Workspace", backref="repositories")

    # Constraints
    __table_args__ = (
        UniqueConstraint("owner_id", "name", name="uq_repository_owner_name"),
    )

    def __repr__(self) -> str:
        return f"<Repository(id={self.id}, name={self.name}, owner_id={self.owner_id})>"


class RepositoryMember(Base):
    """Per-project access grant.

    Confined team roles (``user`` / ``customer``) can only reach a repository
    (the product's "project") if they own it or an admin has granted them access
    here. Full-access roles (owner / admin / agent) ignore this table and see
    every repo in the workspace. Enforced in app/core/access.py.
    """

    __tablename__ = "repository_members"

    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    granted_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<RepositoryMember(repository_id={self.repository_id}, user_id={self.user_id})>"


class RepositoryIdentifierAlias(Base):
    """An old identifier of a project, kept after a rename so CAN-12 links, search and commits still resolve."""

    __tablename__ = "repository_identifier_aliases"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    identifier = Column(String(6), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (UniqueConstraint("repository_id", "identifier", name="uq_repo_identifier_alias"),)
