"""Workspace → Activepieces project mapping (atlas #505, multi-tenant, project-per-workspace).

Additive: 1:1 workspace→AP-project map so connections are natively isolated by AP's project
boundary (see #503 revised design).

Revision ID: 0084
Revises: 0083
"""

from alembic import op
import sqlalchemy as sa


revision = "0084"
down_revision = "0083"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "activepieces_projects",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("ap_project_id", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name=op.f("fk_activepieces_projects_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_activepieces_projects")),
        sa.UniqueConstraint("workspace_id", name="uq_activepieces_projects_workspace"),
    )
    op.create_index(op.f("ix_activepieces_projects_id"), "activepieces_projects", ["id"])
    op.create_index(op.f("ix_activepieces_projects_workspace_id"), "activepieces_projects", ["workspace_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_activepieces_projects_workspace_id"), table_name="activepieces_projects")
    op.drop_index(op.f("ix_activepieces_projects_id"), table_name="activepieces_projects")
    op.drop_table("activepieces_projects")
