"""Custom document metadata field definitions (DMS governance).

A workspace defines metadata FIELDS (label, type, options, required) that apply to its documents —
optionally scoped to one document type (``category_slug``), else to all. The field VALUES live in
``Document.properties`` ({key: value}); this table is the schema that drives rendering + validation
+ (later) search. Adding/removing a field is a data change here, never a migration.
"""

import uuid

from sqlalchemy import Column, String, Boolean, Integer, DateTime, ForeignKey, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID, JSONB

from ..core.database import Base

FIELD_TYPES = ("text", "number", "date", "select", "boolean")


class DocumentFieldDefinition(Base):
    __tablename__ = "document_field_definitions"

    __table_args__ = (
        UniqueConstraint("workspace_id", "category_slug", "key", name="uq_docfield_ws_cat_key"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    # NULL = applies to every document type in the workspace; else only that category slug.
    category_slug = Column(String(80), nullable=True, index=True)
    key = Column(String(80), nullable=False)          # the value key in Document.properties
    label = Column(String(200), nullable=False)
    field_type = Column(String(20), nullable=False, default="text")  # one of FIELD_TYPES
    options = Column(JSONB, nullable=True)            # for select: ["Draft", "Approved", …]
    required = Column(Boolean, nullable=False, default=False, server_default="false")
    sort_order = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<DocumentFieldDefinition(ws={self.workspace_id}, key={self.key}, type={self.field_type})>"
