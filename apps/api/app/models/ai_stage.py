"""Per-(workspace × AI-stage) configuration — two tiers (epic #356).

``AIStageConfig``   — the ADMIN tier: a platform superadmin sets provider/model/key per
                      (workspace, stage), or hard-``disabled`` it (a cost cap the owner
                      can't bypass).
``AIStageOverride`` — the OWNER tier: a workspace owner overrides provider/model/key per
                      (workspace, stage); wins over the admin config (but not over a
                      hard-disable).

Resolution precedence + the (deliberate) absence of a platform-env fallback live in
services/ai_stage_resolver.py. Keys are Fernet-encrypted (core/crypto), never returned.
"""

from sqlalchemy import Column, String, Text, Boolean, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
import uuid

from ..core.database import Base


class AIStageConfig(Base):
    """Admin-tier per-(workspace, stage) AI config."""

    __tablename__ = "ai_stage_config"
    __table_args__ = (
        UniqueConstraint("workspace_id", "stage", name="uq_ai_stage_config_ws_stage"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    stage = Column(String(64), nullable=False)      # one of ai_stages.STAGE_KEYS
    provider = Column(String(32), nullable=True)    # ai_stages.PROVIDER_KEYS (anthropic|openai|google|openrouter|onyx)
    model = Column(String(100), nullable=True)      # single pinned model, incl. prefixed openrouter/… & gemini/… ids
    api_key_enc = Column(Text, nullable=True)       # Fernet-encrypted
    # Hard cap: when true the stage is OFF for this workspace even if the owner has a key.
    disabled = Column(Boolean, nullable=False, server_default="false", default=False)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    def __repr__(self) -> str:
        return (f"<AIStageConfig(ws={self.workspace_id}, stage={self.stage}, "
                f"provider={self.provider}, disabled={self.disabled}, has_key={bool(self.api_key_enc)})>")


class AIStageOverride(Base):
    """Owner-tier per-(workspace, stage) override — wins over the admin config."""

    __tablename__ = "ai_stage_override"
    __table_args__ = (
        UniqueConstraint("workspace_id", "stage", name="uq_ai_stage_override_ws_stage"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    stage = Column(String(64), nullable=False)
    provider = Column(String(32), nullable=True)
    model = Column(String(100), nullable=True)
    api_key_enc = Column(Text, nullable=True)       # Fernet-encrypted
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    def __repr__(self) -> str:
        return (f"<AIStageOverride(ws={self.workspace_id}, stage={self.stage}, "
                f"provider={self.provider}, has_key={bool(self.api_key_enc)})>")
