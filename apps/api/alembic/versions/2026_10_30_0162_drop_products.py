"""Drop the Product concept — repositories (and the workspace) are the only containers.

Data first, then schema:
* A product bound to exactly ONE repository: its repo-less docs move into that repository
  (documents.repository_id), and its repo-less chat sessions are grounded on it. They keep their
  workspace_id, so they stay visible in workspace Documents and keep their workspace grants.
* Any other product (zero or several repositories): its docs are already workspace documents
  (workspace_id set, repository_id NULL) and simply stay that way. Product folders become ordinary
  workspace folders.
* Then drop documents/folders/chat_sessions/repositories.product_id, product_members and products.

The Product Model, per-product business profile, default spec type and product memberships are
discarded (by decision). Downgrade recreates the empty schema only — dropped data is not restored.

Revision ID: 0162
Revises: 0161
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, JSONB


revision = "0162"
down_revision = "0161"
branch_labels = None
depends_on = None

_FK_TABLES = ("documents", "folders", "chat_sessions", "repositories")


def _has_table(t: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(t)


def _has_column(t: str, c: str) -> bool:
    return any(col["name"] == c for col in sa.inspect(op.get_bind()).get_columns(t))


def upgrade() -> None:
    if _has_table("products") and _has_column("repositories", "product_id"):
        # Products with exactly one bound repository → that repository.
        single = """
            SELECT product_id, (array_agg(id))[1] AS repo_id
            FROM repositories WHERE product_id IS NOT NULL
            GROUP BY product_id HAVING count(*) = 1
        """
        if _has_column("documents", "product_id"):
            op.execute(f"""
                UPDATE documents d SET repository_id = s.repo_id
                FROM ({single}) s
                WHERE d.product_id = s.product_id AND d.repository_id IS NULL
            """)
        if _has_column("chat_sessions", "product_id"):
            op.execute(f"""
                UPDATE chat_sessions c SET repository_id = s.repo_id
                FROM ({single}) s
                WHERE c.product_id = s.product_id AND c.repository_id IS NULL
            """)

    for tbl in _FK_TABLES:
        if _has_column(tbl, "product_id"):
            op.execute(f"DROP INDEX IF EXISTS ix_{tbl}_product_id")
            op.drop_column(tbl, "product_id")   # drops its FK constraint with it
    if _has_table("product_members"):
        op.drop_table("product_members")
    if _has_table("products"):
        op.drop_table("products")


def downgrade() -> None:
    if not _has_table("products"):
        op.create_table(
            "products",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", UUID(as_uuid=True),
                      sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("slug", sa.String(200), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("model", JSONB(), nullable=True),
            sa.Column("model_draft", JSONB(), nullable=True),
            sa.Column("model_confirmed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("business_profile", JSONB(), nullable=True),
            sa.Column("default_spec_category", sa.String(200), nullable=True),
            sa.Column("folder_id", UUID(as_uuid=True),
                      sa.ForeignKey("folders.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_by", UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("workspace_id", "slug", name="uq_product_workspace_slug"),
        )
        op.create_index("ix_products_workspace_id", "products", ["workspace_id"])
        op.create_index("ix_products_slug", "products", ["slug"])
    if not _has_table("product_members"):
        op.create_table(
            "product_members",
            sa.Column("product_id", UUID(as_uuid=True),
                      sa.ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("user_id", UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("role", sa.String(32), nullable=False, server_default="member"),
            sa.Column("granted_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_product_members_user_id", "product_members", ["user_id"])
    for tbl in _FK_TABLES:
        if not _has_column(tbl, "product_id"):
            op.add_column(tbl, sa.Column("product_id", UUID(as_uuid=True),
                                         sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True))
            op.create_index(f"ix_{tbl}_product_id", tbl, ["product_id"])
