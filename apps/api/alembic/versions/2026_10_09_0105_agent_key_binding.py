"""Scoped agent keys: bind an agent-user to an AgentDefinition + workspace.

Enforcement increment 1 (docs/agent-tool-enforcement-increment-1.md). A `gpc_` key is "scoped"
when its agent-user is bound to a workspace + AgentDefinition.key — then its ros-tool writes are
confined to that definition's allow-list and its workspace (see services/agent_authz). Nullable →
existing agent keys stay UNBOUND = grandfathered (unchanged full access) until explicitly bound.
Additive + idempotent.

Revision ID: 0105
Revises: 0104
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0105"
down_revision = "0104"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("users", "agent_definition_key"):
        op.add_column("users", sa.Column("agent_definition_key", sa.String(80), nullable=True))
    if not _has_column("users", "agent_workspace_id"):
        op.add_column(
            "users",
            sa.Column("agent_workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_index("ix_users_agent_workspace_id", "users", ["agent_workspace_id"])
        # SET NULL (not CASCADE): dropping a workspace must not delete the user row — it just
        # unbinds the agent. (Workspace teardown should revoke the agent's key separately.)
        op.create_foreign_key(
            "fk_users_agent_workspace_id", "users", "workspaces",
            ["agent_workspace_id"], ["id"], ondelete="SET NULL",
        )


def downgrade() -> None:
    if _has_column("users", "agent_workspace_id"):
        op.drop_constraint("fk_users_agent_workspace_id", "users", type_="foreignkey")
        op.drop_index("ix_users_agent_workspace_id", table_name="users")
        op.drop_column("users", "agent_workspace_id")
    if _has_column("users", "agent_definition_key"):
        op.drop_column("users", "agent_definition_key")
