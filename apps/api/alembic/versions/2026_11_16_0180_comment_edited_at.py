"""Mark comments their author has rewritten (edit your own comment).

Adds ``document_comments.edited_at`` (nullable). Existing comments were never edited, so nothing is
rewritten.

Revision ID: 0180
Revises: 0179
"""

from alembic import op
import sqlalchemy as sa


revision = "0180"
down_revision = "0179"
branch_labels = None
depends_on = None


def _has_column(t: str, c: str) -> bool:
    return c in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(t)}


def upgrade() -> None:
    if not _has_column("document_comments", "edited_at"):
        op.add_column("document_comments", sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    if _has_column("document_comments", "edited_at"):
        op.drop_column("document_comments", "edited_at")
