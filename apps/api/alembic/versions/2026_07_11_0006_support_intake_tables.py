"""Customer-support intake tables (support_customers, support_tickets, support_connectors).

Channel connectors (Slack/Gmail) normalize inbound messages and, when the intake
classifier flags them as issues, create support_tickets. Idempotent on
(channel, source_message_id) so webhook redelivery never duplicates. Connectors are
configured per customer from the Settings UI; secrets are encrypted at rest.

Revision ID: 0006
Revises: 0005
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "support_customers",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("external_ref", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_support_customers")),
    )
    op.create_index(op.f("ix_support_customers_id"), "support_customers", ["id"])
    op.create_index(op.f("ix_support_customers_external_ref"), "support_customers", ["external_ref"])

    op.create_table(
        "support_tickets",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("customer_id", sa.UUID(), nullable=True),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("source_message_id", sa.String(length=255), nullable=False),
        sa.Column("reporter_external_id", sa.String(length=255), nullable=True),
        sa.Column("reporter_display", sa.String(length=255), nullable=True),
        sa.Column("subject", sa.String(length=500), nullable=True),
        sa.Column("body_normalized", sa.Text(), nullable=False),
        sa.Column("raw_meta", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column("classification", sa.String(length=16), nullable=True),
        sa.Column("promoted_issue_id", sa.UUID(), nullable=True),
        sa.Column("parent_ticket_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["support_customers.id"],
                                name=op.f("fk_support_tickets_customer_id_support_customers"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["promoted_issue_id"], ["issues.id"],
                                name=op.f("fk_support_tickets_promoted_issue_id_issues"),
                                ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["parent_ticket_id"], ["support_tickets.id"],
                                name=op.f("fk_support_tickets_parent_ticket_id_support_tickets"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_support_tickets")),
        sa.UniqueConstraint("channel", "source_message_id",
                            name="uq_support_tickets_channel_msg"),
    )
    op.create_index(op.f("ix_support_tickets_id"), "support_tickets", ["id"])
    op.create_index(op.f("ix_support_tickets_customer_id"), "support_tickets", ["customer_id"])
    op.create_index(op.f("ix_support_tickets_promoted_issue_id"), "support_tickets", ["promoted_issue_id"])
    op.create_index(op.f("ix_support_tickets_parent_ticket_id"), "support_tickets", ["parent_ticket_id"])
    op.create_index("ix_support_tickets_status", "support_tickets", ["status"])
    op.create_index("ix_support_tickets_created_at", "support_tickets", ["created_at"])

    op.create_table(
        "support_connectors",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("customer_id", sa.UUID(), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("webhook_token", sa.String(length=64), nullable=False),
        sa.Column("signing_secret_enc", sa.Text(), nullable=True),
        sa.Column("bot_token_enc", sa.Text(), nullable=True),
        sa.Column("oauth_token_enc", sa.Text(), nullable=True),
        sa.Column("routing_ref", sa.String(length=255), nullable=True),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="not_configured"),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["support_customers.id"],
                                name=op.f("fk_support_connectors_customer_id_support_customers"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_support_connectors")),
        sa.UniqueConstraint("customer_id", "channel",
                            name="uq_support_connectors_customer_channel"),
    )
    op.create_index(op.f("ix_support_connectors_id"), "support_connectors", ["id"])
    op.create_index(op.f("ix_support_connectors_customer_id"), "support_connectors", ["customer_id"])
    op.create_index(op.f("ix_support_connectors_webhook_token"), "support_connectors",
                    ["webhook_token"], unique=True)


def downgrade() -> None:
    op.drop_table("support_connectors")
    op.drop_table("support_tickets")
    op.drop_index(op.f("ix_support_customers_external_ref"), table_name="support_customers")
    op.drop_index(op.f("ix_support_customers_id"), table_name="support_customers")
    op.drop_table("support_customers")
