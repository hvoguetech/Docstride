"""PDF annotation model (DMS content-capture: PDF manager).

An overlay annotation layer for a PDF file asset. Annotations are stored SEPARATELY from the
PDF bytes — the original file is never modified — so they are reversible, permission-gated, and
independently versionable. Coordinates are normalized to the page (0..1, origin top-left) so
they survive any render scale. A burn-in export (services/pdf_annotate.py) flattens them onto a
copy of the PDF for sharing outside the app.
"""

from sqlalchemy import Column, String, DateTime, ForeignKey, Integer, Float, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base

# Annotation kinds the overlay + burn-in understand.
ANNOTATION_TYPES = ("highlight", "note", "text")


class PdfAnnotation(Base):
    """One annotation on one page of a PDF file asset."""

    __tablename__ = "pdf_annotations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    file_asset_id = Column(
        UUID(as_uuid=True),
        ForeignKey("file_assets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Which version the annotation was placed against (coords are page-relative, so they stay
    # valid across versions with the same layout; kept for provenance / future per-version views).
    version_number = Column(Integer, nullable=True)
    page = Column(Integer, nullable=False)  # 0-indexed page
    type = Column(String(20), nullable=False, default="note")  # highlight | note | text
    # Normalized rect, 0..1 of the page, origin TOP-LEFT (x,y = top-left corner; w,h = size).
    x = Column(Float, nullable=False, default=0.0)
    y = Column(Float, nullable=False, default=0.0)
    w = Column(Float, nullable=False, default=0.0)
    h = Column(Float, nullable=False, default=0.0)
    color = Column(String(16), nullable=True)  # hex, e.g. "#f6c343"
    body = Column(Text, nullable=True)  # note/text content
    author_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    file_asset = relationship("FileAsset", backref="annotations")
    author = relationship("User")

    def __repr__(self) -> str:
        return f"<PdfAnnotation(id={self.id}, file={self.file_asset_id}, page={self.page}, type={self.type})>"
