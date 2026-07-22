"""Agent pipelines — compose bound agents into an ordered/branching flow (atlas #377).

A pipeline is a workspace-scoped graph: nodes reference agents (by their registry key) and edges
define order/branching. Persisted as one JSON ``graph`` blob (``{nodes, edges}``) that maps
directly to the React Flow editor's state. v1 is authoring + persistence; per-node run dispatch
through the RunEngine is a follow-on.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Column, String, Text, DateTime, ForeignKey, JSON, func
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base


class AgentPipeline(Base):
    """One workspace-authored agent pipeline (a graph of agent nodes + ordering edges)."""

    __tablename__ = "agent_pipelines"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    name = Column(String(160), nullable=False)
    description = Column(Text, nullable=False, default="", server_default="")
    # React Flow graph: {"nodes": [{id, agent_key, position, ...}], "edges": [{id, source, target}]}.
    graph = Column(JSON, nullable=False, default=dict, server_default="{}")
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
