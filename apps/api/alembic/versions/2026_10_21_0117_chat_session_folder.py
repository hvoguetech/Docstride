"""Chat sessions: optional folder for grouping in the Builder rail.

Adds a nullable ``folder`` (a flat, user-defined bucket name per workspace) to ``chat_sessions``.
Additive + idempotent.

Revision ID: 0117
Revises: 0116
"""

from alembic import op
import sqlalchemy as sa


revision = "0117"
down_revision = "0116"
branch_labels = None
depends_on = None


def _has_col(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_col("chat_sessions", "folder"):
        op.add_column("chat_sessions", sa.Column("folder", sa.String(100), nullable=True))
        op.create_index("ix_chat_sessions_folder", "chat_sessions", ["folder"])


def downgrade() -> None:
    if _has_col("chat_sessions", "folder"):
        op.drop_index("ix_chat_sessions_folder", table_name="chat_sessions")
        op.drop_column("chat_sessions", "folder")
