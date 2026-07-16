"""Agent run dispatch fields — runtime + engine_input on agent_runs.

Backs the RunEngine port + Inngest-clean dispatch (Agents control plane, atlas #259). A run
becomes self-describing: ``runtime`` names the engine adapter that executes it and
``engine_input`` holds the kickoff payload, so the worker can rehydrate the whole run from
``run_id`` alone (thin task payload). Both nullable + additive — legacy/hook-captured runs keep
NULL and the pre-existing fat-payload code paths are unaffected until they adopt the port.

Revision ID: 0044
Revises: 0043
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("runtime", sa.String(length=20), nullable=True))
    op.add_column("agent_runs", sa.Column("engine_input", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_runs", "engine_input")
    op.drop_column("agent_runs", "runtime")
