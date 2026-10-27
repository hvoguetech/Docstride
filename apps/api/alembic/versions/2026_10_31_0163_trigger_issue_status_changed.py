"""Automation trigger: issue_status_changed (board status in_progress / blocked / dev_done).

Agent claims, blockers and dev-done hand-offs change the board status; emitting it as an
automation trigger lets rules (and tracker sync) react. Adds one value to the triggerevent enum.

Revision ID: 0163
Revises: 0162
"""

from alembic import op


revision = "0163"
down_revision = "0162"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ADD VALUE can't run inside a transaction block on older Postgres.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE triggerevent ADD VALUE IF NOT EXISTS 'ISSUE_STATUS_CHANGED'")


def downgrade() -> None:
    # Postgres can't drop an enum value; rules using it are removed so the value goes unused.
    op.execute("DELETE FROM automation_rules WHERE trigger_event = 'ISSUE_STATUS_CHANGED'")
