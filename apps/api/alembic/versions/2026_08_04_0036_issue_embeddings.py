"""Issue embeddings — per-issue pgvector embedding for similar-issue detection (atlas #204).

One row per issue (title+body embedded, 1536-d text-embedding-3-small). Powers "possible
duplicate / related" suggestions. Embedding nullable (fail-open without an embed key).

Revision ID: 0036
Revises: 0035
"""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

_DIM = 1536


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
    op.create_table(
        "issue_embeddings",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("issue_id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding", Vector(_DIM), nullable=True),
        sa.Column("embedding_model", sa.String(length=64), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["issue_id"], ["issues.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("issue_id", name="uq_issue_embedding_issue"),
    )
    op.create_index(op.f("ix_issue_embeddings_issue_id"), "issue_embeddings", ["issue_id"])
    op.create_index(op.f("ix_issue_embeddings_repository_id"), "issue_embeddings", ["repository_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_issue_embeddings_repository_id"), table_name="issue_embeddings")
    op.drop_index(op.f("ix_issue_embeddings_issue_id"), table_name="issue_embeddings")
    op.drop_table("issue_embeddings")
