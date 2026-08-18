"""term_resolutions — persisted human-confirmed conflict resolutions (atlas #641, part of #629).

A resolved glossary conflict stores, per workspace, the authoritative definition a human declared for a
term. Detection (#639) skips resolved term_ids so a resolution survives the 6h reconcile. Additive +
idempotent.

Revision ID: 0125
Revises: 0124
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0125"
down_revision = "0124"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("term_resolutions"):
        return
    op.create_table(
        "term_resolutions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("term_id", sa.String(300), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("canonical_definition", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("workspace_id", "term_id", name="uq_term_resolution_ws_term"),
    )
    op.create_index("ix_term_resolutions_workspace_id", "term_resolutions", ["workspace_id"])


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_term_resolutions_workspace_id")
    op.drop_table("term_resolutions")
