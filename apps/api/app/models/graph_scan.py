"""GraphScan — the last stored run of an expensive glossary scan (atlas: persist last run).

The dedup (near-duplicate terms, #636) and conflicts (divergent definitions, #639) scans are
AI-assisted and workspace-heavy (conflicts ships every doc's text to graph-svc), yet were recomputed
on every panel open and never stored. This keeps ONE row per (workspace, kind) — the latest run's
result + when/who — so the panel can show the last run instantly and offer an explicit re-scan.
"""

from sqlalchemy import Column, String, DateTime, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
import uuid

from ..core.database import Base

GRAPH_SCAN_KINDS = ("dedup", "conflicts")


class GraphScan(Base):
    __tablename__ = "graph_scans"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # The graph is workspace-scoped (namespace ws_<workspace_id>), so runs key on the workspace.
    workspace_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    kind = Column(String(16), nullable=False)  # one of GRAPH_SCAN_KINDS

    result = Column(JSONB, nullable=True)       # the graph-svc payload (suggestions / conflicts)
    params = Column(JSONB, nullable=True)       # {min_docs, limit} the run used
    ran_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    ran_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (
        # One stored "last run" per workspace + scan kind — upserted in place.
        UniqueConstraint("workspace_id", "kind", name="uq_graph_scans_workspace_kind"),
        Index("ix_graph_scans_ws_kind", "workspace_id", "kind"),
    )

    def __repr__(self) -> str:
        return f"<GraphScan(workspace_id={self.workspace_id}, kind={self.kind}, ran_at={self.ran_at})>"
