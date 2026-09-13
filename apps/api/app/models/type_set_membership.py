"""Per-workspace membership of a document type in a "type set" (atlas — Types redesign).

A **type set** is the UI face of a Workflow (methodology profile, ``services/workflows.WORKFLOWS``):
the named group of document types a workspace adopts. The set decides which types appear in **New
Document** and which one is **preselected** (the starred default). Workflows themselves are code
built-ins; this table records, PER WORKSPACE, which types belong to a workflow's set and which is
the default — the first per-workspace customization of a workflow (the "flexible external" layer,
mirroring how ``document_template`` / ``workflow_setting`` resolve per-scope over code defaults).

Resolution (``services/type_sets.resolve_members``): if a workspace has any membership rows for a
workflow, they ARE the set; otherwise the effective set falls back to the workflow's code-default
``templates`` values. The first mutation materializes the code default into rows, then applies the
change — so add / remove / make-default always operate on a concrete set.
"""

from sqlalchemy import (
    Column, String, Boolean, Integer, DateTime, ForeignKey, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
import uuid

from ..core.database import Base


class TypeSetMembership(Base):
    """One document type's membership in a workspace's type set (a workflow's adopted type group)."""

    __tablename__ = "type_set_memberships"
    __table_args__ = (
        UniqueConstraint("workspace_id", "workflow_slug", "category_slug",
                         name="uq_type_set_membership"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False, index=True)
    # Which set (workflow/methodology): gstack | spec-kit | kiro | atlas-native.
    workflow_slug = Column(String(64), nullable=False, index=True)
    # Which document type (a document_categories.slug / built-in category slug).
    category_slug = Column(String(80), nullable=False)
    # The starred type — preselected in New Document for this set (one per workspace+workflow).
    is_default = Column(Boolean, nullable=False, server_default="false", default=False)
    sort_order = Column(Integer, nullable=False, server_default="0", default=0)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    def __repr__(self) -> str:
        return (f"<TypeSetMembership(ws={self.workspace_id}, set={self.workflow_slug}, "
                f"type={self.category_slug}, default={self.is_default})>")
