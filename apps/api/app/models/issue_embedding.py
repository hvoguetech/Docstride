"""Per-issue embedding for similar-issue detection (atlas #204, Phase 1).

One row per issue: title+body embedded (OpenAI text-embedding-3-small, 1536-d, via
llm_router.embed — NULL / fail-open without a key). pgvector cosine powers "possible
duplicate / related issue" suggestions (inline at create time + a read endpoint).
`content_hash` lets re-embed skip an unchanged issue. `repository_id` is denormalized so
the nearest-neighbor query is repo-scoped without a join. Embeddings-only, suggest-only —
no LLM, no auto-linking (deferred to later phases).
"""

from sqlalchemy import Column, String, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from pgvector.sqlalchemy import Vector
import uuid

from ..core.database import Base

# Matches CodeChunk.EMBEDDING_DIM / DEDUP_EMBEDDING_MODEL (text-embedding-3-small).
EMBEDDING_DIM = 1536


class IssueEmbedding(Base):
    __tablename__ = "issue_embeddings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    issue_id = Column(
        UUID(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    repository_id = Column(
        UUID(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    content_hash = Column(String(64), nullable=False)          # sha256(title+body); skip re-embed if unchanged
    embedding = Column(Vector(EMBEDDING_DIM), nullable=True)    # NULL when no embed key (feature no-ops)
    embedding_model = Column(String(64), nullable=True)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(), onupdate=func.now(), nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("issue_id", name="uq_issue_embedding_issue"),
    )

    def __repr__(self) -> str:
        return f"<IssueEmbedding(issue_id={self.issue_id}, embedded={self.embedding is not None})>"
