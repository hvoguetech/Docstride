"""Persisted ACTIVE workflow (methodology profile) per scope (atlas #388).

One row per (scope, workspace|repo) naming the active Workflow slug. Resolution precedence
(repo → workspace → platform default gstack) lives in ``services/workflows.resolve_active_slug``,
mirroring how ``document_template`` resolves per-scope structures. The workflow definitions
themselves are code built-ins (``services/workflows.WORKFLOWS``); this table only records WHICH one
is active where.
"""

from sqlalchemy import Column, String, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
import uuid

from ..core.database import Base

WORKFLOW_SETTING_SCOPES = ("workspace", "repo")


class WorkflowSetting(Base):
    """The active workflow slug at a workspace or repo scope."""

    __tablename__ = "workflow_settings"
    __table_args__ = (
        UniqueConstraint("scope", "workspace_id", "repository_id", name="uq_workflow_setting_scope"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    scope = Column(String(16), nullable=False)  # WORKFLOW_SETTING_SCOPES
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True, index=True)
    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True, index=True)
    workflow_slug = Column(String(64), nullable=False)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<WorkflowSetting(scope={self.scope}, slug={self.workflow_slug})>"
