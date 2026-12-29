"""A person's favourites: issues and projects they starred, in the order they arranged them (the
Favourites section of the sidebar). Personal — nobody else sees them."""

import uuid

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from ..core.database import Base


class UserFavorite(Base):
    __tablename__ = "user_favorites"
    __table_args__ = (
        UniqueConstraint("user_id", "issue_id", name="uq_user_favorites_user_issue"),
        # One project favourite per person and project (issue rows share their project, so this only
        # applies to project rows).
        Index("uq_user_favorites_user_project", "user_id", "repository_id", unique=True,
              postgresql_where=text("kind = 'repository'")),
        UniqueConstraint("user_id", "view_id", name="uq_user_favorites_user_view"),
        CheckConstraint("kind IN ('issue', 'repository', 'view')", name="ck_user_favorites_kind"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(16), nullable=False)          # issue | repository | view
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=True)
    # For an issue: its project (kept for lookups); for a project favourite: the project itself.
    repository_id = Column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
    view_id = Column(UUID(as_uuid=True), ForeignKey("saved_views.id", ondelete="CASCADE"), nullable=True)
    position = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    issue = relationship("Issue")
    repository = relationship("Repository")
    view = relationship("SavedView")
