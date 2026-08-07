"""Persisted active-workflow setting per scope (atlas #388).

Revision ID: 0065
Revises: 0064
"""

from alembic import op
import sqlalchemy as sa


revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_settings",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("repository_id", sa.UUID(), nullable=True),
        sa.Column("workflow_slug", sa.String(length=64), nullable=False),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_workflow_settings_workspace_id_workspaces"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_workflow_settings_repository_id_repositories"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"],
                                name=op.f("fk_workflow_settings_created_by_id_users"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workflow_settings")),
        sa.UniqueConstraint("scope", "workspace_id", "repository_id",
                            name="uq_workflow_setting_scope"),
    )
    op.create_index(op.f("ix_workflow_settings_id"), "workflow_settings", ["id"])
    op.create_index(op.f("ix_workflow_settings_workspace_id"), "workflow_settings", ["workspace_id"])
    op.create_index(op.f("ix_workflow_settings_repository_id"), "workflow_settings", ["repository_id"])


def downgrade() -> None:
    op.drop_table("workflow_settings")
