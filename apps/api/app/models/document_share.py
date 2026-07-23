"""Per-document / per-folder sharing grants (atlas #259).

A grant gives one user viewer (read) or editor (edit) access to a single document — or to a
folder, cascading recursively to every doc under it — layered ON TOP of repo/workspace RBAC.
Exactly one of document_id / folder_id is set (enforced by a check constraint). Editor is
content-edit (+ submit-for-review), never release: approve/lock/waive stay human/engineer-only.
"""

import uuid

from sqlalchemy import (
    Column, String, ForeignKey, DateTime, UniqueConstraint, CheckConstraint, Index, func,
)
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base

SHARE_ROLES = ("viewer", "editor")


class DocumentShare(Base):
    __tablename__ = "document_shares"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    # Exactly one target — a document OR a folder.
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=True, index=True,
    )
    folder_id = Column(
        UUID(as_uuid=True), ForeignKey("folders.id", ondelete="CASCADE"), nullable=True, index=True,
    )
    # The grantee.
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    role = Column(String(16), nullable=False)  # one of SHARE_ROLES
    granted_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("document_id", "user_id", name="uq_docshare_doc_user"),
        UniqueConstraint("folder_id", "user_id", name="uq_docshare_folder_user"),
        # XOR: exactly one of document_id / folder_id must be set.
        CheckConstraint(
            "(document_id IS NOT NULL) != (folder_id IS NOT NULL)",
            name="ck_docshare_one_target",
        ),
        Index("ix_docshare_user", "user_id"),
    )

    def __repr__(self) -> str:
        tgt = f"doc={self.document_id}" if self.document_id else f"folder={self.folder_id}"
        return f"<DocumentShare({tgt} -> {self.user_id} as {self.role})>"
