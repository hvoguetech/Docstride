"""External pipelines: event triggers + push delivery.

Adds ``command_triggers`` (bind an event_bus event → a command, so it auto-invokes) and push-delivery
columns on ``commands`` (a signed webhook to the crew's endpoint on invoke, vs. pull-only). Additive
+ idempotent. (docs/external-pipelines-plan.md)

Revision ID: 0107
Revises: 0106
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB


revision = "0107"
down_revision = "0106"
branch_labels = None
depends_on = None


def _has_col(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_col("commands", "delivery_mode"):
        op.add_column("commands", sa.Column("delivery_mode", sa.String(10), nullable=False,
                                            server_default="pull"))
    if not _has_col("commands", "endpoint_url"):
        op.add_column("commands", sa.Column("endpoint_url", sa.String(1024), nullable=True))
    if not _has_col("commands", "signing_secret_enc"):
        op.add_column("commands", sa.Column("signing_secret_enc", sa.Text, nullable=True))

    if not _has_table("command_triggers"):
        op.create_table(
            "command_triggers",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("command_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("commands.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("event_key", sa.String(60), nullable=False, index=True),
            sa.Column("filter", JSONB, nullable=True),
            sa.Column("enabled", sa.Boolean, nullable=False, server_default="true"),
            sa.Column("created_by_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )


def downgrade() -> None:
    if _has_table("command_triggers"):
        op.drop_table("command_triggers")
    for col in ("signing_secret_enc", "endpoint_url", "delivery_mode"):
        if _has_col("commands", col):
            op.drop_column("commands", col)
