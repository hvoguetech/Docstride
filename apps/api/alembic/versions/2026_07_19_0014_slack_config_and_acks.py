"""Per-workspace Slack credentials (workspace_slack_config) + per-customer ack settings.

Revision ID: 0014
Revises: 0013
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_slack_config",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=True),
        sa.Column("client_secret_enc", sa.Text(), nullable=True),
        sa.Column("signing_secret_enc", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_workspace_slack_config_workspace_id_workspaces"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_slack_config")),
        sa.UniqueConstraint("workspace_id", name="uq_workspace_slack_config_workspace"),
    )
    op.create_index(op.f("ix_workspace_slack_config_id"), "workspace_slack_config", ["id"])
    op.create_index(op.f("ix_workspace_slack_config_workspace_id"), "workspace_slack_config", ["workspace_id"])

    op.add_column("support_customers",
                  sa.Column("acks_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")))
    op.add_column("support_customers",
                  sa.Column("ack_templates", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column("support_customers", "ack_templates")
    op.drop_column("support_customers", "acks_enabled")
    op.drop_table("workspace_slack_config")
