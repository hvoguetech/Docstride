"""graph_quality_configs + graph_quality_config_audits — knowledge-graph quality & governance policy
per scope (atlas #638, part of #629). Typed, human-editable detection knobs (dedup confidence floor,
candidate recall, evidence floor, confidence-band cut-offs, conflict sensitivity) resolved repo →
workspace → system default, plus an append-only actor+reason audit trail. Additive + idempotent.

Revision ID: 0129
Revises: 0128
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0129"
down_revision = "0128"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("graph_quality_configs"):
        op.create_table(
            "graph_quality_configs",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True),
            sa.Column("repository_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True),
            sa.Column("dedup_confidence_floor", sa.Numeric(3, 2), nullable=True),
            sa.Column("dedup_jaccard", sa.Numeric(3, 2), nullable=True),
            sa.Column("dedup_acronym_blocking", sa.Boolean(), nullable=True),
            sa.Column("dedup_containment_blocking", sa.Boolean(), nullable=True),
            sa.Column("min_docs", sa.Integer(), nullable=True),
            sa.Column("band_high", sa.Numeric(3, 2), nullable=True),
            sa.Column("conflict_confidence_floor", sa.Numeric(3, 2), nullable=True),
            sa.Column("updated_by", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("workspace_id", name="uq_graph_quality_config_workspace"),
            sa.UniqueConstraint("repository_id", name="uq_graph_quality_config_repository"),
        )
        op.create_index("ix_graph_quality_configs_workspace_id", "graph_quality_configs", ["workspace_id"])
        op.create_index("ix_graph_quality_configs_repository_id", "graph_quality_configs", ["repository_id"])

    if not insp.has_table("graph_quality_config_audits"):
        op.create_table(
            "graph_quality_config_audits",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("repository_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("changed_by", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("changes", postgresql.JSONB(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_graph_quality_audit_ws_created", "graph_quality_config_audits",
                        ["workspace_id", "created_at"])


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_graph_quality_audit_ws_created")
    op.drop_table("graph_quality_config_audits")
    op.execute("DROP INDEX IF EXISTS ix_graph_quality_configs_repository_id")
    op.execute("DROP INDEX IF EXISTS ix_graph_quality_configs_workspace_id")
    op.drop_table("graph_quality_configs")
