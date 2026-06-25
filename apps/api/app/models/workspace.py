"""Workspace model for multi-repo organization."""

from sqlalchemy import Column, String, DateTime, Text, ForeignKey, Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base


class Workspace(Base):
    """Workspace model for grouping repositories."""

    __tablename__ = "workspaces"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    name = Column(
        String(100),
        nullable=False,
        unique=True
    )
    slug = Column(
        String(100),
        nullable=False,
        unique=True,
        index=True
    )
    domain = Column(
        String(255),
        nullable=True,
        unique=True,
        index=True  # the email domain that owns this workspace (one tenant = one workspace)
    )
    description = Column(
        Text,
        nullable=True
    )
    owner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True
    )
    slack_webhook_url = Column(String(500), nullable=True)
    slack_channel = Column(String(100), nullable=True)
    notifications_enabled = Column(Boolean, default=True, nullable=False, server_default="true")
    agent_webhook_url = Column(String(500), nullable=True)  # URL to notify agents of new work
    agent_webhook_secret = Column(String(200), nullable=True)  # shared secret for HMAC signing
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
    owner = relationship("User", backref="owned_workspaces")

    def __repr__(self) -> str:
        return f"<Workspace(id={self.id}, name={self.name}, slug={self.slug})>"
