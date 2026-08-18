"""term_aliases — persisted human-confirmed glossary merges (atlas #637, slice 2 of #629).

A confirmed dedup merge (OMS → Order Management System) is stored per workspace as an alias from the
absorbed term's graph node id to the canonical one. Atlas re-applies these on every graph reindex so the
merge SURVIVES the 6h reconcile (the graph is a derived read-model). Additive + idempotent.

Revision ID: 0124
Revises: 0123
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0124"
down_revision = "0123"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("term_aliases"):
        return
    op.create_table(
        "term_aliases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("alias_term_id", sa.String(300), nullable=False),
        sa.Column("canonical_term_id", sa.String(300), nullable=False),
        sa.Column("alias_label", sa.String(200), nullable=False),
        sa.Column("canonical_label", sa.String(200), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("workspace_id", "alias_term_id", name="uq_term_alias_ws_alias"),
    )
    op.create_index("ix_term_aliases_workspace_id", "term_aliases", ["workspace_id"])


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_term_aliases_workspace_id")
    op.drop_table("term_aliases")
