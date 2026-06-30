"""Document categories — per-workspace editorial classification + is_template flag.

Adds the document_categories table (platform built-ins + per-workspace rows), wires
documents.category_id (SET NULL) and documents.is_template, and seeds the built-in set.

Revision ID: 0021
Revises: 0020
"""

import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


# (slug, name, default_context_type, description, sort_order) — keep in sync with
# models.document_category.BUILTIN_CATEGORIES.
_BUILTINS = [
    ("architecture",    "Architecture",    "durable_knowledge", "System/architecture documentation — slow-changing reference.", 0),
    ("product-spec",    "Product Spec",    "durable_knowledge", "Product specification / PRD describing what to build.", 1),
    ("design-doc",      "Design Doc",      "durable_knowledge", "Technical design document for a feature or change.", 2),
    ("decision-record", "Decision Record", "decision",          "Why we chose X — append-only, superseded not edited.", 3),
    ("runbook",         "Runbook",         "durable_knowledge", "Operational runbook / how-to.", 4),
    ("research-note",   "Research Note",   "working_state",      "Exploratory research, open questions, working notes.", 5),
]


def upgrade() -> None:
    # Reuse the existing context_type enum (created by the documents table); do NOT recreate it.
    ctype = postgresql.ENUM(
        "durable_knowledge", "decision", "working_state", "transcript",
        name="context_type", create_type=False,
    )

    op.create_table(
        "document_categories",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("default_context_type", ctype, nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_builtin", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_document_categories_workspace_id_workspaces"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"],
                                name=op.f("fk_document_categories_created_by_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_categories")),
        sa.UniqueConstraint("workspace_id", "slug", name="uq_document_category_workspace_slug"),
    )
    op.create_index(op.f("ix_document_categories_id"), "document_categories", ["id"])
    op.create_index(op.f("ix_document_categories_workspace_id"), "document_categories", ["workspace_id"])
    op.create_index(op.f("ix_document_categories_slug"), "document_categories", ["slug"])

    op.add_column("documents", sa.Column("category_id", sa.UUID(), nullable=True))
    op.add_column("documents", sa.Column(
        "is_template", sa.Boolean(), server_default="false", nullable=False))
    op.create_foreign_key(
        op.f("fk_documents_category_id_document_categories"),
        "documents", "document_categories", ["category_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index(op.f("ix_documents_category_id"), "documents", ["category_id"])
    op.create_index(op.f("ix_documents_is_template"), "documents", ["is_template"])

    # Seed platform built-ins (workspace_id = NULL).
    cats = sa.table(
        "document_categories",
        sa.column("id", sa.UUID()),
        sa.column("workspace_id", sa.UUID()),
        sa.column("slug", sa.String()),
        sa.column("name", sa.String()),
        sa.column("description", sa.Text()),
        sa.column("default_context_type", ctype),
        sa.column("sort_order", sa.Integer()),
        sa.column("is_builtin", sa.Boolean()),
    )
    op.bulk_insert(cats, [
        {
            "id": uuid.uuid4(), "workspace_id": None, "slug": slug, "name": name,
            "description": desc, "default_context_type": ct, "sort_order": order,
            "is_builtin": True,
        }
        for (slug, name, ct, desc, order) in _BUILTINS
    ])


def downgrade() -> None:
    op.drop_index(op.f("ix_documents_is_template"), table_name="documents")
    op.drop_index(op.f("ix_documents_category_id"), table_name="documents")
    op.drop_constraint(op.f("fk_documents_category_id_document_categories"), "documents", type_="foreignkey")
    op.drop_column("documents", "is_template")
    op.drop_column("documents", "category_id")
    op.drop_index(op.f("ix_document_categories_slug"), table_name="document_categories")
    op.drop_index(op.f("ix_document_categories_workspace_id"), table_name="document_categories")
    op.drop_index(op.f("ix_document_categories_id"), table_name="document_categories")
    op.drop_table("document_categories")
