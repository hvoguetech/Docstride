"""issue_sync_links.echo_hash — narrow core-field hash for inbound echo suppression (atlas #416).

The full ``sync_hash`` can't be reproduced from the provider side (Linear has no issue
``type``, one assignee, may drop labels), so an echo would fail a full-hash comparison.
``echo_hash`` covers only round-trippable fields (title/body/status) to reliably recognize
our own writes bouncing back. Additive + idempotent.

Revision ID: 0068
Revises: 0067
"""

from alembic import op
import sqlalchemy as sa


revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    if table not in insp.get_table_names():
        return False
    return column in {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if not _has_column("issue_sync_links", "echo_hash"):
        op.add_column("issue_sync_links", sa.Column("echo_hash", sa.String(64), nullable=True))


def downgrade() -> None:
    if _has_column("issue_sync_links", "echo_hash"):
        op.drop_column("issue_sync_links", "echo_hash")
