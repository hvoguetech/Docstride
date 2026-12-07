"""Issue subscribers: the people told about changes to an issue (services/issue_subscribers.py).

Separate from assignees. People are subscribed automatically when they create the issue, are assigned to it,
are @mentioned in it or comment on it; anyone who can open the issue can also add or remove subscribers by hand.
Each subscriber gets an in-app notification for comments, status changes (closing and reopening included),
assignee changes and other edits — except for their own changes.
"""

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from ..core.database import Base

SUBSCRIBE_REASONS = ("creator", "assignee", "mention", "commenter", "manual")


class IssueSubscriber(Base):
    __tablename__ = "issue_subscribers"
    __table_args__ = (UniqueConstraint("issue_id", "user_id", name="uq_issue_subscribers_issue_user"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    issue_id = Column(UUID(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    reason = Column(String(12), nullable=False, default="manual")      # SUBSCRIBE_REASONS
    added_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    user = relationship("User", foreign_keys=[user_id])
    added_by = relationship("User", foreign_keys=[added_by_id])
