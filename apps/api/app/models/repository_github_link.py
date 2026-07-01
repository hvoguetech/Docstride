"""Additional GitHub repos a platform project relates to (Phase 3 of repo-agnostic linking).

A platform project (``Repository``) historically bound to ONE GitHub repo via
``Repository.github_owner``/``github_repo``. Real projects span several repos
(frontend + backend + infra), so this join lets a project relate to MANY GitHub
repos. The legacy single-column binding stays as a convenience (PR/branch picker,
clone URL); linking resolution consults both (see issue_ref_linker).
"""

from sqlalchemy import Column, String, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
import uuid

from ..core.database import Base


class RepositoryGitHubLink(Base):
    """One (platform project → GitHub repo) association, beyond the legacy 1:1 column."""

    __tablename__ = "repository_github_links"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    github_owner = Column(String(255), nullable=False)
    github_repo = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        UniqueConstraint("repository_id", "github_owner", "github_repo",
                         name="uq_repository_github_link"),
    )

    def __repr__(self) -> str:
        return (f"<RepositoryGitHubLink(repository_id={self.repository_id}, "
                f"{self.github_owner}/{self.github_repo})>")
