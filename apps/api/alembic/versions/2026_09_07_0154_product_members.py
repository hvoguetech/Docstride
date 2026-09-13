"""product members — per-product access control (pivot: two-level membership)

Product membership is separate from workspace membership: a workspace admin adds people to the
workspace; a product admin then grants specific people access to a product, and a plain member only
sees the products they've been granted. Mirrors repository_members. Backfills each existing product's
creator as a product_admin so nobody loses access when membership filtering turns on.

Revision ID: 0154
Revises: 0153
Create Date: 2026-09-07
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0154"
down_revision = "0153"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "product_members",
        sa.Column("product_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("role", sa.String(length=32), nullable=False, server_default="member"),
        sa.Column("granted_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_product_members_user_id", "product_members", ["user_id"])

    # Backfill: seed each existing product's creator as a product_admin so the creator keeps access
    # once list filtering is enabled. Products with no created_by are only visible to workspace admins.
    op.execute(
        """
        INSERT INTO product_members (product_id, user_id, role, granted_by, created_at)
        SELECT id, created_by, 'product_admin', created_by, now()
        FROM products
        WHERE created_by IS NOT NULL
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_index("ix_product_members_user_id", table_name="product_members")
    op.drop_table("product_members")
