"""Repository statuses: the statuses an issue in one repository can be in, and the columns of its board.

An issue stores only the status ``key`` (``issues.status``), so renaming, recolouring, hiding or reordering a
status applies to every issue at once. Six statuses are predefined and exist for every repository:
To do (``open``), In progress, Waiting, Blocked, Dev done and Closed. They can't be renamed, recoloured or
deleted; To do and Closed can't be hidden either, and To do is always first and Closed always last. Owners and
admins add custom statuses (name + colour) before Closed. A custom status keeps the issue open — only Closed
closes it.

Managed through ``services/repo_statuses.py``. Predefined rows are created the first time a repository's
statuses are read.
"""

import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..core.database import Base

STATUS_COLORS = ("grey", "blue", "amber", "red", "purple", "green", "teal", "pink", "orange")


class RepositoryStatus(Base):
    __tablename__ = "repository_statuses"
    __table_args__ = (UniqueConstraint("repository_id", "key", name="uq_repository_statuses_repo_key"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    key = Column(String(20), nullable=False)          # what issues.status stores (VARCHAR(20))
    label = Column(String(40), nullable=False)
    color = Column(String(12), nullable=False, default="grey", server_default="grey")   # STATUS_COLORS
    position = Column(Integer, nullable=False, default=0, server_default="0")
    predefined = Column(Boolean, nullable=False, default=False, server_default="false")
    hidden = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<RepositoryStatus(key={self.key}, repository={self.repository_id})>"
