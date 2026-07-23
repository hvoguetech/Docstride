"""users.created_by_id — the principal's creator (agent authority ceiling, atlas #392).

Additive, idempotent column: agents (user_type='agent') record the user who created them so an
agent's access can be ceilinged to its creator. NULL for humans / self sign-up. Self-referential
FK ON DELETE SET NULL so deleting a creator doesn't cascade-delete their agents.

Revision ID: 0064
Revises: 0063
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("users", "created_by_id"):
        op.add_column(
            "users",
            sa.Column("created_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_index("ix_users_created_by_id", "users", ["created_by_id"])
        op.create_foreign_key(
            "fk_users_created_by_id_users", "users", "users",
            ["created_by_id"], ["id"], ondelete="SET NULL",
        )


def downgrade() -> None:
    if _has_column("users", "created_by_id"):
        op.drop_constraint("fk_users_created_by_id_users", "users", type_="foreignkey")
        op.drop_index("ix_users_created_by_id", table_name="users")
        op.drop_column("users", "created_by_id")
