"""Pipeline execution record (atlas #377, lifecycle-execution phase).

One run of an agent pipeline against a target spec document. The executor walks the pipeline graph
in TOPOLOGICAL order and dispatches each node's agent through its RunEngine, PAUSING at human gates
between lifecycle phases (e.g. a Plan phase waits for the spec to be approved / ``agent_ready``).
``cursor`` is the index (into the topo order) of the next phase to run — so a paused run resumes
exactly where it stopped. Sequential v1; a durable upgrade rides the LangGraph runtime (#375).

The Spec phase (a ``spec_writer`` node) already delegates to the #436 spec_pipeline; this layer
composes whole agents across the lifecycle and owns the human gates between phases. Accountability
unchanged — each node PROPOSES; a human RELEASES to the next phase.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Column, String, Integer, Text, DateTime, ForeignKey, JSON, func
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base

# pending → running → (completed | failed | waiting). 'waiting' = paused at a human gate before the
# phase at ``cursor`` (e.g. awaiting spec approval); resumes when the human releases.
PIPELINE_RUN_STATUSES = ("pending", "running", "completed", "failed", "waiting")


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    pipeline_id = Column(UUID(as_uuid=True), ForeignKey("agent_pipelines.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True)
    status = Column(String(20), nullable=False, default="pending", server_default="pending", index=True)
    # Index (into the topological order) of the next phase to run; a paused run resumes here.
    cursor = Column(Integer, nullable=False, default=0, server_default="0")
    # [{node_id, agent_key, run_id, status}] — the per-node execution trail (updated as it runs).
    node_states = Column(JSON, nullable=False, default=list, server_default="[]")
    # Why a run is 'waiting' (e.g. "Awaiting spec approval before planning"), for the UI.
    gate_reason = Column(String(255), nullable=True)
    # Pipeline-level goal/payload for a doc-less general run (atlas #536), exposed to nodes as {{ input }}.
    input = Column(Text, nullable=True)
    started_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
