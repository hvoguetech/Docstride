"""Linked Pull Request model for GitHub PR tracking."""

from sqlalchemy import Column, String, DateTime, Integer, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base


class LinkedPullRequest(Base):
    """Linked pull request model for tracking GitHub PRs associated with issues."""

    __tablename__ = "linked_pull_requests"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    github_pr_number = Column(
        Integer,
        nullable=False
    )
    github_pr_url = Column(
        String(500),
        nullable=False
    )
    title = Column(
        String(500),
        nullable=False
    )
    state = Column(
        String(20),
        nullable=False,
        default="open"
    )
    author = Column(
        String(100),
        nullable=True
    )
    branch = Column(
        String(255),
        nullable=True
    )
    ci_status = Column(
        String(20),
        nullable=True
    )
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    merged_at = Column(
        DateTime(timezone=True),
        nullable=True
    )

    # Relationships
    issue = relationship("Issue", backref="linked_prs")
    repository = relationship("Repository", backref="linked_prs")

    def __repr__(self) -> str:
        return f"<LinkedPullRequest(id={self.id}, github_pr_number={self.github_pr_number}, state={self.state})>"
