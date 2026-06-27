"""Outbound notification send-ledger (support_notifications).

One row per intended send; unique dedup_key makes intake→dedup→notify idempotent
(never double-send). FR-5.

Revision ID: 0008
Revises: 0007
"""

from alembic import op
import sqlalchemy as sa


revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "support_notifications",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("ticket_id", sa.UUID(), nullable=False),
        sa.Column("customer_id", sa.UUID(), nullable=True),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("recipient", sa.String(length=255), nullable=True),
        sa.Column("template", sa.String(length=8), nullable=True),
        sa.Column("dedup_key", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=500), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["ticket_id"], ["support_tickets.id"],
                                name=op.f("fk_support_notifications_ticket_id_support_tickets"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_support_notifications")),
        sa.UniqueConstraint("dedup_key", name="uq_support_notifications_dedup_key"),
    )
    op.create_index(op.f("ix_support_notifications_id"), "support_notifications", ["id"])
    op.create_index(op.f("ix_support_notifications_ticket_id"), "support_notifications", ["ticket_id"])
    op.create_index(op.f("ix_support_notifications_customer_id"), "support_notifications", ["customer_id"])
    op.create_index(op.f("ix_support_notifications_dedup_key"), "support_notifications",
                    ["dedup_key"], unique=True)


def downgrade() -> None:
    op.drop_table("support_notifications")
