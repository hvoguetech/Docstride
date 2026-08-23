"""document HTML preview — a spec → self-contained HTML prototype, rendered in the Builder Preview
pane (atlas — /preview command). Stored on the document so it persists + reopens.

``documents.preview_html`` (the generated HTML) + ``preview_revision_number`` (which spec version it
was built from). Nullable + additive + idempotent.

Revision ID: 0143
Revises: 0142
"""

from alembic import op
import sqlalchemy as sa


revision = "0143"
down_revision = "0142"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns("documents")}
    if "preview_html" not in cols:
        op.add_column("documents", sa.Column("preview_html", sa.Text(), nullable=True))
    if "preview_revision_number" not in cols:
        op.add_column("documents", sa.Column("preview_revision_number", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "preview_revision_number")
    op.drop_column("documents", "preview_html")
