"""HNSW cosine index on document_chunks.embedding for fast ANN retrieval (atlas #263).

context_assembly's hybrid retrieval ranks chunks by pgvector cosine distance
(``embedding.cosine_distance(qvec)``) but there was no vector index, so every /ask did a
brute-force scan of all embedded chunks. Add an HNSW cosine index (mirrors the existing
support_tickets one) so top-K is sub-linear as the corpus grows.

Built CONCURRENTLY (outside the migration transaction) so it never locks writes on the live
table — document_chunks is written on every document edit.

Revision ID: 0098
Revises: 0097
"""

from alembic import op


revision = "0098"
down_revision = "0097"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # CONCURRENTLY can't run inside a transaction — use alembic's autocommit block.
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_document_chunks_embedding_hnsw "
            "ON document_chunks USING hnsw (embedding vector_cosine_ops);"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_document_chunks_embedding_hnsw;")
