"""Dedup support: pgvector embedding + verdict columns on support_tickets.

Adds the `vector` extension and the embedding/provenance/verdict columns the dedup
service uses (embed → ANN search → adjudicate). HNSW cosine index for fast top-K.

Revision ID: 0007
Revises: 0006
"""

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

_DIM = 1536


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
    op.add_column("support_tickets", sa.Column("embedding", Vector(_DIM), nullable=True))
    op.add_column("support_tickets", sa.Column("embedding_model", sa.String(length=64), nullable=True))
    op.add_column("support_tickets", sa.Column("content_hash", sa.String(length=64), nullable=True))
    op.add_column("support_tickets", sa.Column("dedup_decision", sa.String(length=32), nullable=True))
    op.add_column("support_tickets", sa.Column("dedup_matched_ticket_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_support_tickets_dedup_matched_ticket_id_support_tickets"),
        "support_tickets", "support_tickets",
        ["dedup_matched_ticket_id"], ["id"], ondelete="SET NULL",
    )
    # HNSW cosine index for ANN candidate retrieval.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_support_tickets_embedding_hnsw "
        "ON support_tickets USING hnsw (embedding vector_cosine_ops);"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_support_tickets_embedding_hnsw;")
    op.drop_constraint(op.f("fk_support_tickets_dedup_matched_ticket_id_support_tickets"),
                       "support_tickets", type_="foreignkey")
    op.drop_column("support_tickets", "dedup_matched_ticket_id")
    op.drop_column("support_tickets", "dedup_decision")
    op.drop_column("support_tickets", "content_hash")
    op.drop_column("support_tickets", "embedding_model")
    op.drop_column("support_tickets", "embedding")
