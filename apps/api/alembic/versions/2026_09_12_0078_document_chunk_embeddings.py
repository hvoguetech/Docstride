"""document_chunks.embedding — pgvector semantic index for docs (atlas #263 Phase 3).

Mirrors CodeChunk.embedding so context_assembly can do hybrid retrieval (cosine + term-overlap).
Additive + idempotent; NULL until embedded, so lexical retrieval is unaffected.

Revision ID: 0078
Revises: 0077
"""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None

_DIM = 1536


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    # pgvector extension is already present (CodeChunk uses it); guard anyway.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    if not _has_column("document_chunks", "embedding"):
        op.add_column("document_chunks", sa.Column("embedding", Vector(_DIM), nullable=True))
    if not _has_column("document_chunks", "embedding_model"):
        op.add_column("document_chunks", sa.Column("embedding_model", sa.String(length=64), nullable=True))


def downgrade() -> None:
    for col in ("embedding_model", "embedding"):
        if _has_column("document_chunks", col):
            op.drop_column("document_chunks", col)
