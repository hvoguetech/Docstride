"""Pipeline runs — one gated execution of an agent pipeline against a target spec document (#377).

Additive: a table tracking a pipeline execution, its per-node state, and a cursor for pause/resume
at the human gates between lifecycle phases.

Revision ID: 0073
Revises: 0072
"""

from alembic import op
import sqlalchemy as sa


revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pipeline_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("pipeline_id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=True),
        sa.Column("repository_id", sa.UUID(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("cursor", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("node_states", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("gate_reason", sa.String(length=255), nullable=True),
        sa.Column("started_by_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name=op.f("fk_pipeline_runs_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pipeline_id"], ["agent_pipelines.id"], name=op.f("fk_pipeline_runs_pipeline_id_agent_pipelines"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], name=op.f("fk_pipeline_runs_document_id_documents"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], name=op.f("fk_pipeline_runs_repository_id_repositories"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["started_by_id"], ["users.id"], name=op.f("fk_pipeline_runs_started_by_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pipeline_runs")),
    )
    op.create_index(op.f("ix_pipeline_runs_id"), "pipeline_runs", ["id"])
    op.create_index(op.f("ix_pipeline_runs_workspace_id"), "pipeline_runs", ["workspace_id"])
    op.create_index(op.f("ix_pipeline_runs_pipeline_id"), "pipeline_runs", ["pipeline_id"])
    op.create_index(op.f("ix_pipeline_runs_status"), "pipeline_runs", ["status"])


def downgrade() -> None:
    op.drop_index(op.f("ix_pipeline_runs_status"), table_name="pipeline_runs")
    op.drop_index(op.f("ix_pipeline_runs_pipeline_id"), table_name="pipeline_runs")
    op.drop_index(op.f("ix_pipeline_runs_workspace_id"), table_name="pipeline_runs")
    op.drop_index(op.f("ix_pipeline_runs_id"), table_name="pipeline_runs")
    op.drop_table("pipeline_runs")
