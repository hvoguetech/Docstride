"""Agent change review + undo (docs/agent-readiness-plan.md, M2).

* issue_events: actor_type (human | agent | api_key), run_id, undone_at / undone_by_id / undo_of_id —
  so people can list agent changes, see the run they came from, and undo them. Existing rows are
  backfilled from the actor's account type (API-key use wasn't recorded before, so those read human).
* workspaces.agent_edits_as_drafts — when on, agent document edits are staged as drafts and only a
  person may publish them.

Additive.

Revision ID: 0168
Revises: 0167
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0168"
down_revision = "0167"
branch_labels = None
depends_on = None


def _has_column(t: str, c: str) -> bool:
    return any(col["name"] == c for col in sa.inspect(op.get_bind()).get_columns(t))


def upgrade() -> None:
    for col in (
        sa.Column("actor_type", sa.String(16), nullable=True),
        sa.Column("run_id", UUID(as_uuid=True), nullable=True),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("undone_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("undo_of_id", UUID(as_uuid=True), sa.ForeignKey("issue_events.id", ondelete="SET NULL"), nullable=True),
    ):
        if not _has_column("issue_events", col.name):
            op.add_column("issue_events", col)
    op.execute("""
        UPDATE issue_events e SET actor_type = CASE WHEN u.user_type = 'agent' THEN 'agent' ELSE 'human' END
        FROM users u WHERE u.id = e.actor_id AND e.actor_type IS NULL
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_issue_events_actor_type_created "
               "ON issue_events (actor_type, created_at) WHERE actor_type IN ('agent', 'api_key')")

    if not _has_column("workspaces", "agent_edits_as_drafts"):
        op.add_column("workspaces", sa.Column("agent_edits_as_drafts", sa.Boolean(), nullable=False,
                                              server_default="false"))


def downgrade() -> None:
    op.drop_column("workspaces", "agent_edits_as_drafts")
    op.execute("DROP INDEX IF EXISTS ix_issue_events_actor_type_created")
    for c in ("undo_of_id", "undone_by_id", "undone_at", "run_id", "actor_type"):
        op.drop_column("issue_events", c)
