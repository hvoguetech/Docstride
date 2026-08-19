"""graph_scans — persist the last dedup / conflicts scan per workspace.

The glossary dedup (#636) + conflicts (#639) scans are AI-assisted and recomputed on every panel
open, never stored. This adds one row per (workspace, kind) holding the latest run's result + when/who,
so the panel shows the last run instantly and re-scan becomes explicit. Idempotent + guarded.

Revision ID: 0128
Revises: 0127
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB

revision = "0128"
down_revision = "0127"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("graph_scans"):
        return
    op.create_table(
        "graph_scans",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("result", JSONB, nullable=True),
        sa.Column("params", JSONB, nullable=True),
        sa.Column("ran_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("ran_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.UniqueConstraint("workspace_id", "kind", name="uq_graph_scans_workspace_kind"),
    )
    op.create_index("ix_graph_scans_ws_kind", "graph_scans", ["workspace_id", "kind"])


def downgrade() -> None:
    if not _has_table("graph_scans"):
        return
    op.drop_index("ix_graph_scans_ws_kind", table_name="graph_scans")
    op.drop_table("graph_scans")
