"""products — first-class Product entity + product_id on repositories & documents (atlas:
Product-centric workflow). A Product is workspace-scoped, keyed by its own id (not a repo); projects
and specs bind to it. Additive + idempotent.

Revision ID: 0132
Revises: 0131
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0132"
down_revision = "0131"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("products"):
        op.create_table(
            "products",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("slug", sa.String(200), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("created_by", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("workspace_id", "slug", name="uq_product_workspace_slug"),
        )
        op.create_index("ix_products_workspace_id", "products", ["workspace_id"])
        op.create_index("ix_products_slug", "products", ["slug"])

    # product_id on repositories + documents (nullable FK; SET NULL so deleting a product unbinds).
    for tbl in ("repositories", "documents"):
        if insp.has_table(tbl):
            cols = {c["name"] for c in insp.get_columns(tbl)}
            if "product_id" not in cols:
                op.add_column(tbl, sa.Column(
                    "product_id", postgresql.UUID(as_uuid=True),
                    sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True))
                op.create_index(f"ix_{tbl}_product_id", tbl, ["product_id"])


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    for tbl in ("repositories", "documents"):
        if insp.has_table(tbl):
            cols = {c["name"] for c in insp.get_columns(tbl)}
            if "product_id" in cols:
                op.execute(f"DROP INDEX IF EXISTS ix_{tbl}_product_id")
                op.drop_column(tbl, "product_id")
    op.execute("DROP INDEX IF EXISTS ix_products_slug")
    op.execute("DROP INDEX IF EXISTS ix_products_workspace_id")
    op.drop_table("products")
