"""Prompt registry — scoped, versioned, project-overridable LLM prompts.

A stage (spec scoring first) resolves its prompt through this table instead of a hardcoded
constant, with precedence repository → workspace → platform → code default. Edits are
human-only and audited: publishing never mutates a row, it deactivates the prior active row
and writes a new version, so the version history is the audit trail.

Only the *rubric* lives here (system_text + user_preamble); the rigid JSON output contract
stays locked in code (docs/prompt-registry-plan.md §2). Advisory stages only.
"""

from sqlalchemy import (
    Column, String, Integer, Text, Boolean, DateTime, ForeignKey, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func, text
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

PROMPT_SCOPES = ("platform", "workspace", "repository")


class PromptTemplate(Base):
    """One published version of an editable prompt at a given scope instance."""

    __tablename__ = "prompt_templates"

    __table_args__ = (
        UniqueConstraint(
            "key", "scope_type", "workspace_id", "repository_id", "version",
            name="uq_prompt_key_scope_version",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    key = Column(String(80), nullable=False, index=True)          # e.g. 'spec.scoring'
    scope_type = Column(String(20), nullable=False)               # platform | workspace | repository
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    version = Column(Integer, nullable=False, default=1, server_default=text("1"))
    system_text = Column(Text, nullable=False)
    user_preamble = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, server_default=text("true"), index=True)
    note = Column(Text, nullable=True)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    created_by = relationship("User")

    def __repr__(self) -> str:
        return f"<PromptTemplate(key={self.key}, scope={self.scope_type}, v={self.version}, active={self.is_active})>"
