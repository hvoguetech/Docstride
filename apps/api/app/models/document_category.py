"""Document categories — human-facing, per-workspace editorial classification.

A category is what KIND of document this is (Architecture, Product Spec, Design Doc, …)
as opposed to ``Document.context_type``, which is the STABLE INTERNAL retrieval taxonomy
(durable_knowledge | decision | working_state | transcript) that drives agent context
ranking. Categories are the flexible external surface; each carries a
``default_context_type`` so a freshly-categorized doc still slots into the right internal
bucket. Following "stable internals, flexible externals" — config (categories) never
reaches the retrieval invariants.

Scope: ``workspace_id IS NULL`` rows are platform built-ins available in every workspace;
rows with a ``workspace_id`` are that workspace's own additions. A repository resolves its
available categories as (platform built-ins ∪ its workspace's categories).

``is_template`` lives on the Document, NOT here — it is an orthogonal flag, so any category
can have template instances (a Product Spec template, an Architecture template, …).
"""

from sqlalchemy import (
    Column, String, Text, Integer, Boolean, DateTime, ForeignKey, UniqueConstraint, Enum,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base
from .document import ContextType


class DocumentCategory(Base):
    """One document category at a scope (platform built-in or workspace-defined)."""

    __tablename__ = "document_categories"

    __table_args__ = (
        UniqueConstraint("workspace_id", "slug", name="uq_document_category_workspace_slug"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    # NULL = platform built-in (available in every workspace); else a workspace's own category.
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    slug = Column(String(80), nullable=False, index=True)   # stable key, e.g. 'product-spec'
    name = Column(String(120), nullable=False)              # display, e.g. 'Product Spec'
    description = Column(Text, nullable=True)
    # The internal retrieval bucket a doc of this category defaults into.
    default_context_type = Column(
        Enum(ContextType, name="context_type", create_type=False),
        nullable=False, default=ContextType.durable_knowledge,
    )
    sort_order = Column(Integer, nullable=False, server_default="0", default=0)
    # Seeded platform defaults — protected from rename/delete so retrieval mappings stay stable.
    is_builtin = Column(Boolean, nullable=False, server_default="false", default=False)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    workspace = relationship("Workspace")
    created_by = relationship("User")

    def __repr__(self) -> str:
        return f"<DocumentCategory(slug={self.slug}, workspace_id={self.workspace_id}, builtin={self.is_builtin})>"


# Platform built-ins seeded at migration time (workspace_id = NULL). slug → (name, ctype, desc).
BUILTIN_CATEGORIES = [
    ("architecture",    "Architecture",    ContextType.durable_knowledge, "System/architecture documentation — slow-changing reference."),
    ("product-spec",    "Product Spec",    ContextType.durable_knowledge, "Product specification / PRD describing what to build."),
    ("design-doc",      "Design Doc",      ContextType.durable_knowledge, "Technical design document for a feature or change."),
    ("decision-record", "Decision Record", ContextType.decision,          "Why we chose X — append-only, superseded not edited."),
    ("adr",             "Architecture Decision Record", ContextType.decision, "A single architecture decision (Nygard/MADR): status, context, decision, consequences. Append-only — superseded, not edited. Standalone or an addendum to a spec."),
    ("runbook",         "Runbook",         ContextType.durable_knowledge, "Operational runbook / how-to."),
    ("research-note",   "Research Note",   ContextType.working_state,      "Exploratory research, open questions, working notes."),
    ("backend-dev",     "Backend Development Spec", ContextType.durable_knowledge, "Implementation spec for backend work — checked against a required structure (goal, scope, data model, API contract, permissions, error handling, ACs, tests, …)."),
    # SDD format-conformance categories (atlas #380) — external requirement-doc formats atlas can author.
    ("spec-kit-spec",   "Spec Kit — Spec",  ContextType.durable_knowledge, "Spec Kit spec.md — requirements, scenarios, acceptance criteria (what & why, no implementation)."),
    ("spec-kit-plan",   "Spec Kit — Plan",  ContextType.durable_knowledge, "Spec Kit plan.md — the technical plan (architecture, data model, contracts, phases)."),
    ("spec-kit-tasks",  "Spec Kit — Tasks", ContextType.working_state,      "Spec Kit tasks.md — the ordered, dependency-aware task breakdown."),
    ("gstack-plan",     "gstack Plan",      ContextType.durable_knowledge, "gstack plan-review artifact — locked scope, architecture, and the test matrix."),
    ("ears-prd",        "EARS PRD",         ContextType.durable_knowledge, "PRD with requirements in EARS syntax (Kiro-style)."),
]
