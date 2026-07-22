"""Agent roles — governed capability catalog + agent role assignment.

`agent_roles` stores per-workspace overrides of the built-in roles and workspace-authored custom
roles (built-in defaults live in code: app/models/agent_role.BUILTIN_ROLES). `agent_definitions`
gains a nullable `role_key` so an agent can be assigned a role and inherit its capabilities; NULL
or the 'custom' role means the agent uses its own tool_policy. Additive + backward-compatible.

Revision ID: 0057
Revises: 0056
"""

from alembic import op
import sqlalchemy as sa


revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_roles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("label", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("capabilities", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("is_builtin", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_agent_roles_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"],
                                name=op.f("fk_agent_roles_created_by_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_roles")),
        sa.UniqueConstraint("workspace_id", "key", name="uq_agent_role_workspace_key"),
    )
    op.create_index(op.f("ix_agent_roles_id"), "agent_roles", ["id"])
    op.create_index(op.f("ix_agent_roles_workspace_id"), "agent_roles", ["workspace_id"])

    op.add_column("agent_definitions", sa.Column("role_key", sa.String(length=80), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_definitions", "role_key")
    op.drop_index(op.f("ix_agent_roles_workspace_id"), table_name="agent_roles")
    op.drop_index(op.f("ix_agent_roles_id"), table_name="agent_roles")
    op.drop_table("agent_roles")
