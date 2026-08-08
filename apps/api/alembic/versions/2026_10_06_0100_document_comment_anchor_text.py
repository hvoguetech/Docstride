"""document_comments.anchor_text — text-quote anchor for line comments (atlas #254 hardening).

Stores the verbatim text of a comment's line span so the annotate view can re-locate the comment by
matching the quote in the current content across revisions (GitHub/#540 model), instead of trusting
raw line numbers that drift. Additive, nullable, idempotent.

Revision ID: 0100
Revises: 0099
"""

from alembic import op
import sqlalchemy as sa


revision = "0100"
down_revision = "0099"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("document_comments", "anchor_text"):
        op.add_column("document_comments", sa.Column("anchor_text", sa.Text(), nullable=True))


def downgrade() -> None:
    if _has_column("document_comments", "anchor_text"):
        op.drop_column("document_comments", "anchor_text")
