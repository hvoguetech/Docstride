"""product default feature-spec type — the document category/template new feature specs default to
(atlas — add/modify-a-feature journey). A product-scoped /spec inherits this so feature specs open
with the right template structure instead of category-less.

``products.default_spec_category`` = a category slug (nullable). Additive + idempotent.

Revision ID: 0141
Revises: 0140
"""

from alembic import op
import sqlalchemy as sa


revision = "0141"
down_revision = "0140"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns("products")}
    if "default_spec_category" not in cols:
        op.add_column("products", sa.Column("default_spec_category", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("products", "default_spec_category")
