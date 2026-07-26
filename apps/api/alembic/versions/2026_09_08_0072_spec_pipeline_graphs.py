"""Custom spec pipeline graphs — workspace-authored stage graphs (atlas #436).

Additive: a new ``spec_pipeline_graphs`` table (mirrors ``agent_pipelines``). Nothing else changes,
so existing rows/behavior are untouched; a workspace with no active graph keeps its workflow's
built-in spec pipeline.

Revision ID: 0072
Revises: 0071
"""

from alembic import op
import sqlalchemy as sa


revision = "0072"
down_revision = "0071"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "spec_pipeline_graphs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("graph", sa.JSON(), server_default="{}", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_spec_pipeline_graphs_id", "spec_pipeline_graphs", ["id"])
    op.create_index("ix_spec_pipeline_graphs_workspace_id", "spec_pipeline_graphs", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_spec_pipeline_graphs_workspace_id", table_name="spec_pipeline_graphs")
    op.drop_index("ix_spec_pipeline_graphs_id", table_name="spec_pipeline_graphs")
    op.drop_table("spec_pipeline_graphs")
