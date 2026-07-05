"""Per-workspace LLM credentials — a workspace's own Anthropic API key (encrypted).

Mirrors WorkspaceGitHubConfig / WorkspaceSlackConfig: each workspace may bring its own
key, used instead of the platform env (settings.ANTHROPIC_API_KEY) for that workspace's
spec scoring + extraction. Left unset → falls back to the platform env. An optional model
override lets a workspace pin a different Anthropic model.
"""

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
import uuid

from ..core.database import Base


class WorkspaceLLMConfig(Base):
    """Per-workspace Anthropic credentials (configurable in Settings; key encrypted)."""

    __tablename__ = "workspace_llm_config"

    # Uniqueness comes from the named constraint in __table_args__ (matching the migration,
    # which pairs it with a plain non-unique index); the column just carries index=True.
    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_workspace_llm_config_workspace"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    anthropic_api_key_enc = Column(Text, nullable=True)   # Fernet-encrypted
    anthropic_model = Column(String(100), nullable=True)  # optional per-workspace model override
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<WorkspaceLLMConfig(workspace_id={self.workspace_id}, has_key={bool(self.anthropic_api_key_enc)})>"
