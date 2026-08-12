"""External pipelines (pull-loop): commands + command_invocations.

External-pipelines transport, first slice (docs/external-pipelines-plan.md). A `command` binds an
invocable slug to a minted SCOPED agent (a bound agent-user, from mint-key); invoking it enqueues a
`command_invocation` the customer-hosted crew PULLs (GET /agent/work), runs, and returns an outcome
for (POST /agent/outcomes → a governed proposal pending human ratification). The "external agent" is
the scoped agent-user itself, so no separate table is needed. Additive + idempotent.

Revision ID: 0106
Revises: 0105
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB


revision = "0106"
down_revision = "0105"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_table("commands"):
        op.create_table(
            "commands",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("slug", sa.String(80), nullable=False),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("description", sa.Text, nullable=True),
            # The minted scoped agent-user that handles this command (its key auths the crew).
            sa.Column("agent_user_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True),
            sa.Column("input_schema", JSONB, nullable=True),
            sa.Column("enabled", sa.Boolean, nullable=False, server_default="true"),
            sa.Column("created_by_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("workspace_id", "slug", name="uq_commands_workspace_slug"),
        )

    if not _has_table("command_invocations"):
        op.create_table(
            "command_invocations",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("command_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("commands.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True),
            # Denormalized so the pull query filters by the calling agent without a join.
            sa.Column("agent_user_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True),
            sa.Column("correlation_token", sa.String(64), nullable=False, unique=True, index=True),
            sa.Column("status", sa.String(16), nullable=False, server_default="pending", index=True),
            sa.Column("payload", JSONB, nullable=True),
            sa.Column("outcome", JSONB, nullable=True),
            sa.Column("error", sa.Text, nullable=True),
            sa.Column("proposal_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("invoked_by_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    if _has_table("command_invocations"):
        op.drop_table("command_invocations")
    if _has_table("commands"):
        op.drop_table("commands")
