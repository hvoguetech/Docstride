"""Agent trace: message_subtype on human message events.

Classifies human-authored ``message`` events so the directions a person gives an
agent during a run are cleanly retrievable: kickoff (opening ask) | steer (mid-run
direction) | interrupt (ESC stop). Additive + nullable (NULL for every
non-user-message event); no backfill — classification is applied at ingest going
forward and by transcript re-ingest for existing runs.

Revision ID: 0032
Revises: 0031
"""

from alembic import op
import sqlalchemy as sa


revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_trace_events",
        sa.Column("message_subtype", sa.String(length=16), nullable=True),
    )
    # Retrieval pattern is "the steers/interrupts for run X" — a partial index keeps
    # that scan cheap without bloating the index with the NULL majority (assistant/
    # tool/system rows).
    op.create_index(
        "ix_agent_trace_events_message_subtype",
        "agent_trace_events",
        ["run_id", "message_subtype"],
        postgresql_where=sa.text("message_subtype IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_agent_trace_events_message_subtype", table_name="agent_trace_events")
    op.drop_column("agent_trace_events", "message_subtype")
