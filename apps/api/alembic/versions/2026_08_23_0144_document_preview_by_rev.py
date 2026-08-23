"""document previews per revision — keep a prototype per spec VERSION (atlas — /preview vN) so you can
switch between them in the Preview pane, instead of the single latest-wins slot.

``documents.preview_html_by_rev`` = JSONB map {revision_number(str) → html}. The existing
``preview_html`` / ``preview_revision_number`` stay as the latest-generated (default selection +
back-compat). Nullable + additive + idempotent.

Revision ID: 0144
Revises: 0143
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0144"
down_revision = "0143"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns("documents")}
    if "preview_html_by_rev" not in cols:
        op.add_column("documents", sa.Column("preview_html_by_rev", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "preview_html_by_rev")
