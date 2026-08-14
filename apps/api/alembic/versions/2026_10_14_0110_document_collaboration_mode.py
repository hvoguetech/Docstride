"""Per-document collaboration mode (async | live) for multi-user PRD editing.

Scaffold for the collaborative-PRD initiative: 'async' (today's lock + revisions) is the default;
'live' (real-time co-edit) lands in Phase 1. Additive, backfilled via server_default.

Revision ID: 0110
Revises: 0109
"""

from alembic import op
import sqlalchemy as sa


revision = "0110"
down_revision = "0109"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("documents", "collaboration_mode"):
        op.add_column(
            "documents",
            sa.Column("collaboration_mode", sa.String(length=10), nullable=False,
                      server_default="async"),
        )


def downgrade() -> None:
    if _has_column("documents", "collaboration_mode"):
        op.drop_column("documents", "collaboration_mode")
