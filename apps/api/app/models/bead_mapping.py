"""Mapping between our spec sections and Beads tasks."""

from sqlalchemy import Column, String, DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid
from ..core.database import Base


class BeadMapping(Base):
    __tablename__ = "bead_mappings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    spec_section_id = Column(UUID(as_uuid=True), ForeignKey("spec_sections.id", ondelete="CASCADE"), nullable=True, index=True)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=True, index=True)
    bead_id = Column(String(50), nullable=False, unique=True, index=True)  # bd-a1b2 format
    bead_type = Column(String(20), default="task")  # task, bug, epic, message
    sync_status = Column(String(20), default="synced")  # synced, pending, conflict
    last_synced_at = Column(DateTime(timezone=True), server_default=func.now())
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    section = relationship("SpecSection", backref="bead_mapping")
    issue = relationship("Issue", backref="bead_mapping")
