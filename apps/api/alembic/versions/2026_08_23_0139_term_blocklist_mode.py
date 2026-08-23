"""term_blocklist.mode — soft (hide, keep definition) vs hard (purge) glossary removal (atlas #665).

Existing rows are hard purges → default 'hard'. Additive + idempotent.

Revision ID: 0139
Revises: 0138
"""

from alembic import op
import sqlalchemy as sa


revision = "0139"
down_revision = "0138"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("term_blocklist"):
        cols = {c["name"] for c in insp.get_columns("term_blocklist")}
        if "mode" not in cols:
            op.add_column("term_blocklist",
                          sa.Column("mode", sa.String(length=10), nullable=False, server_default="hard"))


def downgrade() -> None:
    op.drop_column("term_blocklist", "mode")
