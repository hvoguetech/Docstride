"""Custom spec-generation pipelines — workspace-authored stage graphs (atlas #436).

Mirrors ``agent_pipeline.AgentPipeline`` (a React Flow ``{nodes, edges}`` JSON blob), but the nodes
are spec PIPELINE STAGES (from the stage catalog) rather than agents. A workspace can clone a
built-in pipeline (``atlas-default`` / ``interleaved-verified``), edit the graph on the React Flow
canvas, and mark ONE active; the active graph overrides the workflow's built-in ``spec_pipeline``
for that workspace. The driver runs whatever ordered stage list the graph resolves to
(``spec_pipeline.definitions.stages_from_graph``)."""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Column, String, Text, DateTime, ForeignKey, JSON, func
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base


class SpecPipelineGraph(Base):
    """One workspace-authored spec pipeline (a graph of stage nodes + ordering edges)."""

    __tablename__ = "spec_pipeline_graphs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    name = Column(String(160), nullable=False)
    description = Column(Text, nullable=False, default="", server_default="")
    # React Flow graph: {"nodes": [{id, type:'stage', data:{stageKey, config}, position}], "edges":[…]}.
    graph = Column(JSON, nullable=False, default=dict, server_default="{}")
    # At most one active per workspace — the active graph overrides the workflow's built-in pipeline.
    is_active = Column(Boolean, nullable=False, default=False, server_default="false")
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
