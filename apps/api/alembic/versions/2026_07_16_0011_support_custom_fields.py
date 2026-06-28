"""Per-customer custom fields: catalog (support_custom_field_def) + ticket values JSONB.

Revision ID: 0011
Revises: 0010
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("support_tickets",
                  sa.Column("custom_fields", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    # GIN index for filtering tickets by custom field values (custom_fields @> '{...}').
    op.create_index("ix_support_tickets_custom_fields", "support_tickets", ["custom_fields"],
                    postgresql_using="gin")

    op.create_table(
        "support_custom_field_def",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("customer_id", sa.UUID(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("field_type", sa.String(length=16), nullable=False, server_default="text"),
        sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("required", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["support_customers.id"],
                                name=op.f("fk_support_custom_field_def_customer_id_support_customers"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_support_custom_field_def")),
        sa.UniqueConstraint("customer_id", "key", name="uq_support_custom_field_customer_key"),
    )
    op.create_index(op.f("ix_support_custom_field_def_id"), "support_custom_field_def", ["id"])
    op.create_index(op.f("ix_support_custom_field_def_customer_id"), "support_custom_field_def", ["customer_id"])


def downgrade() -> None:
    op.drop_table("support_custom_field_def")
    op.drop_index("ix_support_tickets_custom_fields", table_name="support_tickets")
    op.drop_column("support_tickets", "custom_fields")
