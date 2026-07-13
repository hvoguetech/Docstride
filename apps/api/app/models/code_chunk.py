"""Semantic code index — retrieval-ready chunks of a repo's source (Planner substrate).

One row per code chunk (a symbol or a window of a source file), carrying the text, an
optional embedding (OpenAI text-embedding-3-small, 1536-d, via llm_router.embed — fails
open when no key), and the source file's hash so unchanged files are skipped on reindex.
Retrieval is hybrid (services/code_index): pgvector cosine + Postgres full-text (FTS over
content), merged with Reciprocal Rank Fusion. Workspace-scoped so the Planner can search
across all repos in a workspace. See atlas #130 (Turso-guide design on Postgres).
"""

from sqlalchemy import Column, String, Text, Integer, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from pgvector.sqlalchemy import Vector
import uuid

from ..core.database import Base

# OpenAI text-embedding-3-small dimensionality (matches DEDUP_EMBEDDING_MODEL / SupportTicket).
EMBEDDING_DIM = 1536


class CodeChunk(Base):
    __tablename__ = "code_chunks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # Denormalized for workspace-wide (cross-repo) search without a join (nullable: repo
    # may not belong to a workspace). Kept in sync with the repo's workspace at index time.
    workspace_id = Column(UUID(as_uuid=True), nullable=True, index=True)

    path = Column(String(1024), nullable=False)          # repo-relative file path
    chunk_index = Column(Integer, nullable=False, default=0, server_default="0")  # order within the file
    symbol = Column(String(255), nullable=True)          # nearest function/class, if detected
    language = Column(String(32), nullable=True)
    content = Column(Text, nullable=False)
    token_count = Column(Integer, nullable=False, default=0, server_default="0")

    # Source FILE hash — lets reindex skip a file whose content is unchanged.
    file_hash = Column(String(64), nullable=False, index=True)
    embedding = Column(Vector(EMBEDDING_DIM), nullable=True)   # NULL when no embed key (FTS still works)
    embedding_model = Column(String(64), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)

    # The FTS GIN index (to_tsvector('english', content)) is created via raw SQL in the
    # migration — it can't be rendered by create_all (regconfig literal), and FTS queries
    # work without it (just unindexed) in the create_all-built dev/test DB.
    __table_args__ = (
        UniqueConstraint("repository_id", "path", "chunk_index", name="uq_code_chunk_repo_path_idx"),
    )

    def __repr__(self) -> str:
        return f"<CodeChunk(repo={self.repository_id}, {self.path}#{self.chunk_index})>"
