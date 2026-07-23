"""Run lesson embeddings — semantic recall of lessons (atlas #259).

Adds content_hash + a pgvector embedding to run_lessons so promoted lessons can be surfaced by
relevance (cosine) to a task, reusing the existing llm_router.embed path. Additive/nullable —
fail-open (NULL vector) when no embed key.

Revision ID: 0049
Revises: 0048
"""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run_lessons", sa.Column("content_hash", sa.String(length=64), nullable=True))
    op.add_column("run_lessons", sa.Column("embedding", Vector(1536), nullable=True))
    op.add_column("run_lessons", sa.Column("embedding_model", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("run_lessons", "embedding_model")
    op.drop_column("run_lessons", "embedding")
    op.drop_column("run_lessons", "content_hash")
