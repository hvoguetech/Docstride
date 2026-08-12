"""External-pipeline commands + their invocation queue (docs/external-pipelines-plan.md).

A ``Command`` binds an invocable slug to a minted SCOPED agent (a bound agent-user). Invoking it
enqueues a ``CommandInvocation`` that a customer-hosted crew PULLs (GET /agent/work), runs on its own
infra, and returns an outcome for (POST /agent/outcomes) — which lands as a governed proposal pending
human ratification. The crew authenticates with the agent's scoped ``gpc_`` key, so scoped-key
enforcement (services/agent_authz) confines what it may read/write while it runs.
"""

import uuid

from sqlalchemy import (
    Column, String, Text, Boolean, DateTime, ForeignKey, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from ..core.database import Base

INVOCATION_STATUSES = ("pending", "claimed", "done", "failed")


class Command(Base):
    __tablename__ = "commands"
    __table_args__ = (UniqueConstraint("workspace_id", "slug", name="uq_commands_workspace_slug"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    slug = Column(String(80), nullable=False)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    agent_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    input_schema = Column(JSONB, nullable=True)
    enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    # Delivery: 'pull' (crew polls GET /agent/work) or 'push' (we POST a signed envelope to
    # endpoint_url on invoke). signing_secret_enc lets the crew verify the push is from us.
    delivery_mode = Column(String(10), nullable=False, default="pull", server_default="pull")
    endpoint_url = Column(String(1024), nullable=True)
    signing_secret_enc = Column(Text, nullable=True)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    agent_user = relationship("User", foreign_keys=[agent_user_id])


class CommandTrigger(Base):
    """Bind an event_bus event to a command → the command auto-invokes when the event fires."""

    __tablename__ = "command_triggers"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    command_id = Column(UUID(as_uuid=True), ForeignKey("commands.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    event_key = Column(String(60), nullable=False, index=True)
    filter = Column(JSONB, nullable=True)   # optional top-level key==value match on the event data
    enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CommandInvocation(Base):
    __tablename__ = "command_invocations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    command_id = Column(UUID(as_uuid=True), ForeignKey("commands.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
                          nullable=False, index=True)
    agent_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    correlation_token = Column(String(64), nullable=False, unique=True, index=True)
    status = Column(String(16), nullable=False, default="pending", server_default="pending", index=True)
    payload = Column(JSONB, nullable=True)
    outcome = Column(JSONB, nullable=True)
    error = Column(Text, nullable=True)
    proposal_id = Column(UUID(as_uuid=True), nullable=True)
    invoked_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    claimed_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    command = relationship("Command", foreign_keys=[command_id])
