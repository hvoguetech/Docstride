"""Per-document share LINK — a secret, revocable link that grants viewer access on open (atlas #272).

Unlike ``DocumentShare`` (a grant to one specific user), a share link is a capability: any signed-in
user who opens the link is granted viewer access to the document (claim-on-open), much like a doc
share link. The raw token is stored so the link stays retrievable/copyable later — acceptable here
because it is viewer-only, revocable, and grants access to a spec the owner deliberately shared.
Lookups are by ``token``; ``revoked_at`` (set → dead) makes "Disable link" instant.
"""

import uuid

from sqlalchemy import Column, String, ForeignKey, DateTime, Index, func
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base


class DocumentShareLink(Base):
    __tablename__ = "document_share_links"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    token = Column(String(64), nullable=False, unique=True, index=True)  # secrets.token_urlsafe(32)
    role = Column(String(16), nullable=False, default="viewer")          # viewer only, for now
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)          # set → the link is dead
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_doc_share_links_doc_active", "document_id", "revoked_at"),
    )

    def __repr__(self) -> str:
        return f"<DocumentShareLink(doc={self.document_id}, revoked={self.revoked_at is not None})>"
