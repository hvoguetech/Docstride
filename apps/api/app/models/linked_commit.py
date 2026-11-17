"""Linked Commit model for associating git commits with issues."""

from sqlalchemy import Column, String, Text, DateTime, Integer, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
import uuid

from ..core.database import Base


class LinkedCommit(Base):
    """A git commit associated with an issue — the commit-level analogue of
    LinkedPullRequest. Records which commits carry an issue's implementation.

    Distinct from CIRun.commit_sha / AgentRun.git_commit, which are CI/telemetry
    provenance side-fields: this is a first-class issue↔commit link surfaced on the
    ticket (and on its activity trail via the 'commit_linked' event)."""

    __tablename__ = "linked_commits"

    # A commit links to an issue at most once — re-linking the same sha upserts the
    # existing row rather than duplicating it (the link endpoint relies on this).
    __table_args__ = (
        UniqueConstraint("issue_id", "commit_sha", name="uq_linked_commit_issue_sha"),
    )

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
    )
    issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # The round this happened in (docs/agent-loop-plan.md, step 2); set on insert by services/rounds.
    round_id = Column(UUID(as_uuid=True), ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True, index=True)
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    commit_sha = Column(String(64), nullable=False, index=True)
    message = Column(Text, nullable=True)          # commit message (first line / full)
    author = Column(String(255), nullable=True)
    commit_url = Column(String(500), nullable=True)  # e.g. the GitHub commit URL
    branch = Column(String(255), nullable=True)
    # Optional link to the PR that carried this commit (a plain number, not a FK —
    # the commit can be recorded before any PR row exists).
    pr_number = Column(Integer, nullable=True)
    committed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    issue = relationship("Issue", backref="linked_commits")
    repository = relationship("Repository", backref="linked_commits")

    def __repr__(self) -> str:
        return f"<LinkedCommit(id={self.id}, commit_sha={self.commit_sha[:8] if self.commit_sha else None})>"
