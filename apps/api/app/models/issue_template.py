"""Issue templates: a project's reusable starting points for a new issue."""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.sql import func

from ..core.database import Base


class IssueTemplate(Base):
    __tablename__ = "issue_templates"
    __table_args__ = (UniqueConstraint("repository_id", "name", name="uq_issue_templates_repo_name"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    name = Column(String(80), nullable=False)
    title = Column(String(255), nullable=False, default="")   # what the new issue's title starts as
    body = Column(Text, nullable=False, default="")
    type = Column(String(20), nullable=False, default="task")
    priority = Column(String(10), nullable=False, default="normal")
    estimate = Column(Integer, nullable=True)
    label_ids = Column(JSONB, nullable=False, default=list)
    created_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
