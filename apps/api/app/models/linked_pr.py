"""Linked Pull Request model for GitHub PR tracking."""

from sqlalchemy import Column, String, DateTime, Integer, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base


class LinkedPullRequest(Base):
    """Linked pull request model for tracking GitHub PRs associated with issues."""

    __tablename__ = "linked_pull_requests"

    # A PR is linked to an issue at most once — re-linking the same PR upserts the
    # existing row rather than creating a duplicate (the link endpoint relies on this,
    # as does the CI-ingest ci_status mirror which looks up by this pair).
    __table_args__ = (
        UniqueConstraint("issue_id", "github_pr_number", name="uq_linked_pr_issue_number"),
    )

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
    # The round this happened in (docs/agent-loop-plan.md, step 2); set on insert by services/rounds.
    round_id = Column(UUID(as_uuid=True), ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True, index=True)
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

    # ── Spec provenance (atlas #180) ──
    # Which spec document + revision this PR was built against, stamped at link time from the
    # issue's primary linked spec (mirrors AgentRun.spec_revision_id). Nullable: a PR on an
    # issue with no linked spec — or one linked before this shipped — leaves both NULL.
    # ON DELETE SET NULL so deleting a spec/revision never cascades away the PR link.
    spec_document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    spec_revision_id = Column(
        UUID(as_uuid=True),
        ForeignKey("document_revisions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Relationships
    issue = relationship("Issue", backref="linked_prs")
    repository = relationship("Repository", backref="linked_prs")

    def __repr__(self) -> str:
        return f"<LinkedPullRequest(id={self.id}, github_pr_number={self.github_pr_number}, state={self.state})>"
