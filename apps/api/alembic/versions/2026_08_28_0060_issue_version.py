"""Optimistic-concurrency version column on issues (atlas #347).

Idempotent column add: no-op where the column already exists, a real add on the adopted prod DB.
Existing rows get version=1 via server_default. Additive only.

Revision ID: 0060
Revises: 0059
"""

from alembic import op
import sqlalchemy as sa


revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("issues", "version"):
        op.add_column(
            "issues",
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        )


def downgrade() -> None:
    if _has_column("issues", "version"):
        op.drop_column("issues", "version")
