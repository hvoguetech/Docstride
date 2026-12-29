"""Batch review on documents: pending comments submitted together.

Adds ``document_comments.pending`` (bool, default false) and ``document_comments.batch_id``
(nullable UUID). Existing comments were all posted on their own, so they stay non-pending with
no batch.

Renumbered from 0182 (2026-12-19): master already uses 0182 for repository_statuses. The
upgrade is idempotent (column checks), so a dev DB that ran it as 0182 is safe to run it again.

Revision ID: 0193
Revises: 0192
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0193"
down_revision = "0192"
branch_labels = None
depends_on = None


def _has_column(t: str, c: str) -> bool:
    return c in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(t)}


def upgrade() -> None:
    if not _has_column("document_comments", "pending"):
        op.add_column("document_comments", sa.Column(
            "pending", sa.Boolean(), nullable=False, server_default=sa.text("false")))
        op.create_index("ix_document_comments_pending", "document_comments", ["pending"])
    if not _has_column("document_comments", "batch_id"):
        op.add_column("document_comments", sa.Column("batch_id", postgresql.UUID(as_uuid=True), nullable=True))
        op.create_index("ix_document_comments_batch_id", "document_comments", ["batch_id"])


def downgrade() -> None:
    if _has_column("document_comments", "batch_id"):
        op.drop_index("ix_document_comments_batch_id", table_name="document_comments")
        op.drop_column("document_comments", "batch_id")
    if _has_column("document_comments", "pending"):
        op.drop_index("ix_document_comments_pending", table_name="document_comments")
        op.drop_column("document_comments", "pending")
