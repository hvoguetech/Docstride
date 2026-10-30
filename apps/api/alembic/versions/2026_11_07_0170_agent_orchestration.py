"""Agent orchestration (docs/agent-readiness-plan.md, M4).

* event_outbox — every event_bus event is recorded with each handler's result; failed handlers are
  retried by the worker (with backoff) instead of being lost.
* command_schedules — run a workspace command (and so its agent) on a cron schedule.
* idempotency_keys — an agent's write sent with an ``Idempotency-Key`` header is applied once; a retry
  gets the stored response back.

Additive.

Revision ID: 0170
Revises: 0169
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "0170"
down_revision = "0169"
branch_labels = None
depends_on = None


def _has_table(t: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(t)


def upgrade() -> None:
    if not _has_table("event_outbox"):
        op.create_table(
            "event_outbox",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("event_type", sa.String(64), nullable=False),
            sa.Column("payload", JSONB(), nullable=True),
            sa.Column("actor_id", UUID(as_uuid=True), nullable=True),
            sa.Column("actor_type", sa.String(16), nullable=True),
            sa.Column("status", sa.String(16), nullable=False, server_default="pending"),  # pending | delivered | failed
            sa.Column("handlers", JSONB(), nullable=True),   # {handler_name: "ok" | "error: ..."}
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_event_outbox_status_next", "event_outbox", ["status", "next_attempt_at"])
        op.create_index("ix_event_outbox_created", "event_outbox", ["created_at"])

    if not _has_table("command_schedules"):
        op.create_table(
            "command_schedules",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("command_id", UUID(as_uuid=True), sa.ForeignKey("commands.id", ondelete="CASCADE"), nullable=False),
            sa.Column("workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
            sa.Column("cron", sa.String(120), nullable=False),
            sa.Column("payload", JSONB(), nullable=True),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_command_schedules_workspace", "command_schedules", ["workspace_id"])

    if not _has_table("idempotency_keys"):
        op.create_table(
            "idempotency_keys",
            sa.Column("credential_hash", sa.String(64), primary_key=True),
            sa.Column("key", sa.String(200), primary_key=True),
            sa.Column("method", sa.String(10), nullable=False),
            sa.Column("path", sa.String(1024), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="processing"),  # processing | done
            sa.Column("status_code", sa.Integer(), nullable=True),
            sa.Column("response_body", sa.Text(), nullable=True),
            sa.Column("content_type", sa.String(120), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_idempotency_keys_created", "idempotency_keys", ["created_at"])


def downgrade() -> None:
    op.drop_table("idempotency_keys")
    op.drop_table("command_schedules")
    op.drop_table("event_outbox")
