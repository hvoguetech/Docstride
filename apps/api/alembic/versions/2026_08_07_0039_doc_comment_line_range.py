"""Add line-range anchor to document_comments (GitHub-style line comments, atlas #254).

Adds nullable ``line_start`` / ``line_end`` so a review comment can pin to a 1-based inclusive
span of lines of the revision it was made on. Null for existing doc/section-level comments, so
the change is purely additive and safe on the adopted prod DB.

Revision ID: 0039
Revises: 0038
"""

from alembic import op
import sqlalchemy as sa


revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if not _has_column("document_comments", "line_start"):
        op.add_column("document_comments", sa.Column("line_start", sa.Integer(), nullable=True))
    if not _has_column("document_comments", "line_end"):
        op.add_column("document_comments", sa.Column("line_end", sa.Integer(), nullable=True))


def downgrade() -> None:
    if _has_column("document_comments", "line_end"):
        op.drop_column("document_comments", "line_end")
    if _has_column("document_comments", "line_start"):
        op.drop_column("document_comments", "line_start")
