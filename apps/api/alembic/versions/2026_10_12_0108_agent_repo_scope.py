"""Optional repo-level scope for a minted agent key.

A scoped key is bound to a workspace + AgentDefinition; this adds an OPTIONAL ``agent_repository_id``
so a key can be confined to a single repository within that workspace (else it's workspace-wide, the
existing behavior). Enforced in services/agent_authz. Nullable → additive + backward-compatible.

Revision ID: 0108
Revises: 0107
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0108"
down_revision = "0107"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("users", "agent_repository_id"):
        op.add_column(
            "users",
            sa.Column("agent_repository_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_index("ix_users_agent_repository_id", "users", ["agent_repository_id"])
        # SET NULL: dropping the repo unbinds the scope (never deletes the user).
        op.create_foreign_key(
            "fk_users_agent_repository_id", "users", "repositories",
            ["agent_repository_id"], ["id"], ondelete="SET NULL",
        )


def downgrade() -> None:
    if _has_column("users", "agent_repository_id"):
        op.drop_constraint("fk_users_agent_repository_id", "users", type_="foreignkey")
        op.drop_index("ix_users_agent_repository_id", table_name="users")
        op.drop_column("users", "agent_repository_id")
