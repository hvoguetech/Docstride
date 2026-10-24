"""When each user last opened each issue — the baseline for the issue page's "what changed since you
last viewed" banner. Server-side so it follows the user across browsers and devices."""

from sqlalchemy import Column, DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func

from ..core.database import Base


class IssueView(Base):
    __tablename__ = "issue_views"

    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), primary_key=True)
    last_viewed_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
