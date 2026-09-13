"""folders.product_id — first-class per-product Knowledge (pivot)

A product's Knowledge is a folder subtree. Tagging each folder with the owning product (NULL = a
workspace-level documentation folder) makes it first-class rather than inferred by ancestry — new
folders inherit product_id from their parent, and the product-root folder is tagged on creation.
Backfills every existing product folder subtree from its ``products.folder_id`` root downward.

Revision ID: 0155
Revises: 0154
Create Date: 2026-09-07
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0155"
down_revision = "0154"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "folders",
        sa.Column("product_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_folders_product_id", "folders", ["product_id"])

    # Backfill: propagate the owning product id from each product-root folder down its whole subtree.
    op.execute(
        """
        WITH RECURSIVE roots AS (
            SELECT f.id AS folder_id, p.id AS pid
            FROM folders f JOIN products p ON p.folder_id = f.id
            UNION ALL
            SELECT c.id, r.pid
            FROM folders c JOIN roots r ON c.parent_id = r.folder_id
        )
        UPDATE folders SET product_id = roots.pid
        FROM roots WHERE folders.id = roots.folder_id
        """
    )


def downgrade() -> None:
    op.drop_index("ix_folders_product_id", table_name="folders")
    op.drop_column("folders", "product_id")
