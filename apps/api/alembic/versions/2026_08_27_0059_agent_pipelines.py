"""Agent pipelines — workspace-scoped graphs composing agents into an ordered/branching flow.

Additive: a single table storing the pipeline graph as JSON. Authoring/persistence only; per-node
execution is a follow-on.

Revision ID: 0059
Revises: 0058
"""

from alembic import op
import sqlalchemy as sa


revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_pipelines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("graph", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_agent_pipelines_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"],
                                name=op.f("fk_agent_pipelines_created_by_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_pipelines")),
    )
    op.create_index(op.f("ix_agent_pipelines_id"), "agent_pipelines", ["id"])
    op.create_index(op.f("ix_agent_pipelines_workspace_id"), "agent_pipelines", ["workspace_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_agent_pipelines_workspace_id"), table_name="agent_pipelines")
    op.drop_index(op.f("ix_agent_pipelines_id"), table_name="agent_pipelines")
    op.drop_table("agent_pipelines")
