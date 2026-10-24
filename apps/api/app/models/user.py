"""User model."""

from sqlalchemy import Column, String, DateTime, Text, JSON, Boolean, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
import uuid

from ..core.database import Base


class User(Base):
    """User model for authentication and authorization."""

    __tablename__ = "users"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    username = Column(
        String(20),
        unique=True,
        index=True,
        nullable=False
    )
    email = Column(
        String(255),
        unique=True,
        index=True,
        nullable=False
    )
    password_hash = Column(
        String(255),
        nullable=True  # NULL for OAuth-only users (e.g. Google sign-in)
    )
    google_id = Column(
        String(255),
        nullable=True,
        unique=True,
        index=True  # Google OIDC 'sub' claim
    )
    oauth_provider = Column(
        String(50),
        nullable=True  # "google" for OAuth users; NULL for password users
    )
    avatar_url = Column(
        Text,
        nullable=True
    )
    user_type = Column(
        String(20),
        default="human",
        nullable=False  # "human" or "agent"
    )
    agent_config = Column(
        JSON,
        nullable=True  # agent-specific config: { "model": "claude-3", "capabilities": [...] }
    )
    # The user who created this principal. Set for agents (user_type='agent') so an agent's
    # authority can be ceilinged to its creator — an agent never exceeds its creating user's
    # boundaries (atlas #392). NULL for humans / self sign-up. SET NULL keeps agents on
    # creator deletion (they just lose the ceiling link).
    created_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # SHA-256 hex digest of the agent API key — never the key itself (see core.security).
    api_key = Column(
        String(64),
        nullable=True,
        unique=True,
        index=True
    )
    # Non-secret display hint ("gpc_…abcd") — the full key is only shown once.
    api_key_hint = Column(String(16), nullable=True)
    # Platform-level superadmin — gates the cross-workspace AI-config dashboard (epic #356).
    # Distinct from per-workspace RBAC roles; only a handful of platform operators.
    is_superadmin = Column(
        Boolean,
        nullable=False,
        server_default="false",
        default=False,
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

    def __repr__(self) -> str:
        return f"<User(id={self.id}, username={self.username})>"