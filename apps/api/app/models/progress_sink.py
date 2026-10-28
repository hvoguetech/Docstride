"""Progress sinks — where a workspace forwards its agent journal events (agent work journal, part F).

Progress tracking is a separate product (it exposes an MCP server); Atlas stays the system of record
and forwards a copy of each journal event to every enabled sink subscribed to it. ``kind`` is
``mcp`` (Atlas calls ``tool_name`` on the sink's MCP server) or ``webhook`` (signed JSON POST).
No sinks = Atlas-only."""

import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.sql import func

from ..core.database import Base

SINK_KINDS = ("mcp", "webhook")
SINK_EVENTS = ("progress", "plan_updated", "plan_step_updated", "status_changed",
               "question", "answer", "question_resolved", "subtasks_created")


class ProgressSink(Base):
    __tablename__ = "progress_sinks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    kind = Column(String(16), nullable=False, default="mcp")
    enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    endpoint_url = Column(Text, nullable=False)
    # Encrypted JSON {"type": "bearer", "token": ...} | {"type": "header", "name": ..., "value": ...}
    auth_encrypted = Column(Text, nullable=True)
    events = Column(JSONB, nullable=False, default=list)
    tool_name = Column(String(120), nullable=True)
    arg_map = Column(JSONB, nullable=True)
    last_delivery_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
