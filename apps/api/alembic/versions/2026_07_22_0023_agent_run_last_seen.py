"""Agent liveness: agent_runs.last_seen (heartbeat/event anchor for the stale reaper).

Revision ID: 0023
Revises: 0022
"""

from alembic import op
import sqlalchemy as sa


revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add nullable first, backfill from started_at, then enforce NOT NULL with a default.
    op.add_column("agent_runs", sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE agent_runs SET last_seen = COALESCE(ended_at, started_at, now()) WHERE last_seen IS NULL")
    op.alter_column("agent_runs", "last_seen", nullable=False, server_default=sa.text("now()"))
    op.create_index(op.f("ix_agent_runs_last_seen"), "agent_runs", ["last_seen"])


def downgrade() -> None:
    op.drop_index(op.f("ix_agent_runs_last_seen"), table_name="agent_runs")
    op.drop_column("agent_runs", "last_seen")
