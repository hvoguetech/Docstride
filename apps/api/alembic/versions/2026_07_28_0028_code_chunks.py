"""Semantic code index — code_chunks (pgvector embedding + FTS GIN) for the Planner.

Revision ID: 0028
Revises: 0027
(Chained after the concurrent 0027 telemetry migration to keep a single linear head.)
"""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

_DIM = 1536


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
    op.create_table(
        "code_chunks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("path", sa.String(length=1024), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("symbol", sa.String(length=255), nullable=True),
        sa.Column("language", sa.String(length=32), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("file_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding", Vector(_DIM), nullable=True),
        sa.Column("embedding_model", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_code_chunks_repository_id_repositories"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_code_chunks")),
        sa.UniqueConstraint("repository_id", "path", "chunk_index", name="uq_code_chunk_repo_path_idx"),
    )
    op.create_index(op.f("ix_code_chunks_id"), "code_chunks", ["id"])
    op.create_index(op.f("ix_code_chunks_repository_id"), "code_chunks", ["repository_id"])
    op.create_index(op.f("ix_code_chunks_workspace_id"), "code_chunks", ["workspace_id"])
    op.create_index(op.f("ix_code_chunks_file_hash"), "code_chunks", ["file_hash"])
    # FTS GIN index for the keyword half of hybrid search.
    op.execute("CREATE INDEX ix_code_chunks_fts ON code_chunks "
               "USING gin (to_tsvector('english', content));")


def downgrade() -> None:
    op.drop_table("code_chunks")
