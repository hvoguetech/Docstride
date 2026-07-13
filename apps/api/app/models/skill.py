"""Workspace skills — reusable capability instructions for agents.

A skill is a named, reusable unit of guidance (SKILL.md-style: a name, a when-to-use
description, and a markdown body) scoped to a workspace. Agents discover skills on demand
via the MCP (list_skills → get_skill) and/or hydrate them to disk from the workspace's
object-storage bucket at container start — the DB is the single source of truth, never the
Docker image.

Human-owned (accountability-sits-with-humans): the workspace owner authors/edits skills;
agents read them.
"""

from sqlalchemy import (
    Column, String, Text, Integer, Boolean, DateTime, ForeignKey, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base


class Skill(Base):
    """One reusable agent skill at a workspace."""

    __tablename__ = "skills"

    __table_args__ = (
        UniqueConstraint("workspace_id", "slug", name="uq_skill_workspace_slug"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    slug = Column(String(80), nullable=False, index=True)     # stable key → SKILL.md folder name
    name = Column(String(160), nullable=False)                # display name / SKILL.md `name`
    description = Column(Text, nullable=False)                # when-to-use / trigger; SKILL.md `description`
    body = Column(Text, nullable=False, default="", server_default="")  # SKILL.md markdown body (no frontmatter)
    is_active = Column(Boolean, nullable=False, server_default="true", default=True, index=True)
    version = Column(Integer, nullable=False, server_default="1", default=1)  # bumped on each edit
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    workspace = relationship("Workspace")
    created_by = relationship("User")

    def __repr__(self) -> str:
        return f"<Skill(slug={self.slug}, workspace_id={self.workspace_id}, active={self.is_active})>"


def render_skill_md(name: str, description: str, body: str) -> str:
    """Render a skill as a Claude Code SKILL.md (YAML frontmatter + markdown body).

    Used when materializing skills to the workspace bucket for on-disk agent activation.
    """
    def _esc(v: str) -> str:
        v = (v or "").replace("\n", " ").strip()
        return v.replace('"', '\\"')
    return (
        "---\n"
        f'name: "{_esc(name)}"\n'
        f'description: "{_esc(description)}"\n'
        "---\n\n"
        f"{(body or '').strip()}\n"
    )
