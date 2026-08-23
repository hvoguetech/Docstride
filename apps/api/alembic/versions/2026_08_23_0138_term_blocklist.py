"""term_blocklist — durable, human-confirmed glossary term removals (atlas #664).

A removed term is deleted from the derived graph AND recorded here so re-ingesting its source docs won't
re-extract it (Atlas re-applies the blocklist on every /extract-terms). Additive + idempotent.

Revision ID: 0138
Revises: 0137
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0138"
down_revision = "0137"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("term_blocklist"):
        op.create_table(
            "term_blocklist",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
            sa.Column("term_id", sa.String(length=300), nullable=False),
            sa.Column("label", sa.String(length=200), nullable=False),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("blocked_by", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("workspace_id", "term_id", name="uq_term_blocklist_ws_term"),
        )
        op.create_index("ix_term_blocklist_workspace_id", "term_blocklist", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_term_blocklist_workspace_id", table_name="term_blocklist")
    op.drop_table("term_blocklist")
