"""Custom document metadata (DMS governance) — field definitions + value store.

Adds ``documents.properties`` (JSONB value bag) and ``document_field_definitions`` (per-workspace,
optionally per-type field schema). Additive + idempotent.

Revision ID: 0091
Revises: 0090
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0091"
down_revision = "0090"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def _has_table(table: str) -> bool:
    return table in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_column("documents", "properties"):
        op.add_column("documents", sa.Column("properties", postgresql.JSONB(), nullable=True))

    if not _has_table("document_field_definitions"):
        op.create_table(
            "document_field_definitions",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
            sa.Column("category_slug", sa.String(length=80), nullable=True),
            sa.Column("key", sa.String(length=80), nullable=False),
            sa.Column("label", sa.String(length=200), nullable=False),
            sa.Column("field_type", sa.String(length=20), nullable=False, server_default="text"),
            sa.Column("options", postgresql.JSONB(), nullable=True),
            sa.Column("required", sa.Boolean(), nullable=False, server_default="false"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.UniqueConstraint("workspace_id", "category_slug", "key", name="uq_docfield_ws_cat_key"),
        )
        op.create_index("ix_document_field_definitions_workspace_id", "document_field_definitions", ["workspace_id"])
        op.create_index("ix_document_field_definitions_category_slug", "document_field_definitions", ["category_slug"])


def downgrade() -> None:
    if _has_table("document_field_definitions"):
        op.drop_table("document_field_definitions")
    if _has_column("documents", "properties"):
        op.drop_column("documents", "properties")
