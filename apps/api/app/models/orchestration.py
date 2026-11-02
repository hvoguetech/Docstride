"""Agent orchestration records (docs/agent-readiness-plan.md, M4): the durable event log, command
schedules and idempotency keys."""

import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.sql import func

from ..core.database import Base


class EventOutbox(Base):
    """One emitted event_bus event and how each handler fared. Failed handlers are retried by the
    worker (services/event_outbox.retry_due) until they succeed or attempts run out."""
    __tablename__ = "event_outbox"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_type = Column(String(64), nullable=False)
    payload = Column(JSONB, nullable=True)
    actor_id = Column(UUID(as_uuid=True), nullable=True)
    actor_type = Column(String(16), nullable=True)
    status = Column(String(16), nullable=False, default="pending", server_default="pending")
    handlers = Column(JSONB, nullable=True)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    last_error = Column(Text, nullable=True)
    next_attempt_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    delivered_at = Column(DateTime(timezone=True), nullable=True)


class CommandSchedule(Base):
    """Run a workspace command on a cron schedule (five fields, UTC)."""
    __tablename__ = "command_schedules"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    command_id = Column(UUID(as_uuid=True), ForeignKey("commands.id", ondelete="CASCADE"), nullable=False)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    cron = Column(String(120), nullable=False)
    payload = Column(JSONB, nullable=True)
    enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    last_run_at = Column(DateTime(timezone=True), nullable=True)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class IdempotencyKey(Base):
    """A write sent with ``Idempotency-Key``: the first response is stored and replayed on retries."""
    __tablename__ = "idempotency_keys"

    credential_hash = Column(String(64), primary_key=True)
    key = Column(String(200), primary_key=True)
    method = Column(String(10), nullable=False)
    path = Column(String(1024), nullable=False)
    status = Column(String(16), nullable=False, default="processing", server_default="processing")
    status_code = Column(Integer, nullable=True)
    response_body = Column(Text, nullable=True)
    content_type = Column(String(120), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
