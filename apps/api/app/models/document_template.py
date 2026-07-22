"""Per-document-type structure templates (atlas #372).

ONE source of truth for a document category's structure: an author-editable markdown ``body_md``
parsed into an ordered list of ``sections`` — ``[{key, title, hint, required}]``. Scope-resolved
like ``prompt_registry`` (repo → workspace → platform → code default). Consumed by the structure
linter (``services/spec_structure``) today; later by the generator, scaffolding, and the AC bar's
required/optional model (superseding the ``spec_body_parse.is_prose_section`` heuristic).
"""

import uuid

from sqlalchemy import Column, String, Text, Integer, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func, text
from sqlalchemy.orm import relationship

from ..core.database import Base

TEMPLATE_SCOPES = ("platform", "workspace", "repo")


class DocumentTemplate(Base):
    """A category's required-structure definition at one scope (platform/workspace/repo)."""

    __tablename__ = "document_templates"

    __table_args__ = (
        UniqueConstraint("category_slug", "scope", "workspace_id", "repository_id",
                         name="uq_document_template_scope"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    category_slug = Column(String(80), nullable=False, index=True)      # DocumentCategory.slug
    scope = Column(String(16), nullable=False, default="workspace", server_default="workspace")  # TEMPLATE_SCOPES
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True, index=True)
    repository_id = Column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True, index=True)
    body_md = Column(Text, nullable=False, default="", server_default="")
    # Parsed [{key,title,hint,required}] — kept in sync with body_md on write.
    sections = Column(JSONB, nullable=False, default=list, server_default="[]")
    version = Column(Integer, nullable=False, default=1, server_default="1")
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    workspace = relationship("Workspace")
    repository = relationship("Repository")

    def __repr__(self) -> str:
        return f"<DocumentTemplate(slug={self.category_slug}, scope={self.scope})>"
