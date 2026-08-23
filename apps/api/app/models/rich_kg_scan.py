"""RichKgScan — the last saved rich-KG scan for a folder (atlas #669).

The rich-KG (typed entities + relations via the Semantica service) is extracted from a folder's documents
on demand. That's an LLM call per doc, so we persist ONE row per (workspace, folder): the last scan's
result + counts + when/who. The panel loads it instantly and shows it until an explicit re-scan replaces
it (upsert in place). Derived/rebuildable — not a source of truth.
"""

from sqlalchemy import Column, Integer, DateTime, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
import uuid

from ..core.database import Base


class RichKgScan(Base):
    __tablename__ = "rich_kg_scans"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(UUID(as_uuid=True), nullable=False)
    folder_id = Column(UUID(as_uuid=True), ForeignKey("folders.id", ondelete="CASCADE"), nullable=False)

    result = Column(JSONB, nullable=True)          # {entities:[...], relations:[...]}
    entity_count = Column(Integer, nullable=False, server_default="0")
    relation_count = Column(Integer, nullable=False, server_default="0")
    doc_count = Column(Integer, nullable=False, server_default="0")
    ran_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    ran_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (
        UniqueConstraint("workspace_id", "folder_id", name="uq_rich_kg_scans_ws_folder"),
        Index("ix_rich_kg_scans_ws_folder", "workspace_id", "folder_id"),
    )

    def __repr__(self) -> str:
        return f"<RichKgScan(ws={self.workspace_id}, folder={self.folder_id}, ran_at={self.ran_at})>"
