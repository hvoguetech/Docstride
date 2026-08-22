"""product folder — a workspace Documents folder named after each product (atlas #662).

Created on product create; documents shared during onboarding (and later product uploads) land here.
``products.folder_id`` → folders.id (SET NULL if the folder is removed). Additive + idempotent.

Revision ID: 0137
Revises: 0136
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0137"
down_revision = "0136"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    p_cols = {c["name"] for c in insp.get_columns("products")}
    if "folder_id" not in p_cols:
        op.add_column("products", sa.Column("folder_id", postgresql.UUID(as_uuid=True), nullable=True))
        op.create_index("ix_products_folder_id", "products", ["folder_id"])
        op.create_foreign_key(
            "fk_products_folder_id", "products", "folders",
            ["folder_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint("fk_products_folder_id", "products", type_="foreignkey")
    op.drop_index("ix_products_folder_id", table_name="products")
    op.drop_column("products", "folder_id")
