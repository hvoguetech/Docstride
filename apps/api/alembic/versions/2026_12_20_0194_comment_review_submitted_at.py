"""Batch review: when a review was submitted.

Adds ``document_comments.submitted_at`` (nullable timestamptz), set on every comment of a batch
when the reviewer presses "Submit review". ``created_at`` is when each comment was *drafted*,
which can be days earlier, so it can't order batches or tell an agent waiting for feedback that
a new review has arrived. Backfills existing batches with their latest comment's ``created_at``
(the best value available).

Revision ID: 0194
Revises: 0193
"""

from alembic import op
import sqlalchemy as sa


revision = "0194"
down_revision = "0193"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("document_comments", sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        "UPDATE document_comments c SET submitted_at = b.at FROM ("
        " SELECT batch_id, max(created_at) AS at FROM document_comments"
        " WHERE batch_id IS NOT NULL GROUP BY batch_id) b"
        " WHERE c.batch_id = b.batch_id"
    )


def downgrade() -> None:
    op.drop_column("document_comments", "submitted_at")
