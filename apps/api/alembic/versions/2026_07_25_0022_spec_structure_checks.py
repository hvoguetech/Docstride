"""Spec structure checks (spec_structure_checks) + seed the Backend Development Spec category.

Revision ID: 0022
Revises: 0021
"""

import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "spec_structure_checks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("revision_id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("category_slug", sa.String(length=80), nullable=True),
        sa.Column("element_key", sa.String(length=60), nullable=False),
        sa.Column("element_title", sa.String(length=120), nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("evidence_span", sa.Text(), nullable=True),
        sa.Column("suggestion", sa.Text(), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("prompt_key", sa.String(length=80), nullable=True),
        sa.Column("prompt_version", sa.Integer(), nullable=True),
        sa.Column("prompt_scope", sa.String(length=20), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"],
                                name=op.f("fk_spec_structure_checks_document_id_documents"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["revision_id"], ["document_revisions.id"],
                                name=op.f("fk_spec_structure_checks_revision_id_document_revisions"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_spec_structure_checks_repository_id_repositories"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_spec_structure_checks")),
        sa.UniqueConstraint("revision_id", "element_key", name="uq_spec_structure_revision_element"),
    )
    op.create_index(op.f("ix_spec_structure_checks_id"), "spec_structure_checks", ["id"])
    op.create_index(op.f("ix_spec_structure_checks_document_id"), "spec_structure_checks", ["document_id"])
    op.create_index(op.f("ix_spec_structure_checks_revision_id"), "spec_structure_checks", ["revision_id"])
    op.create_index(op.f("ix_spec_structure_checks_repository_id"), "spec_structure_checks", ["repository_id"])

    # Seed the "Backend Development Spec" platform category (workspace_id = NULL) if absent.
    ctype = postgresql.ENUM(
        "durable_knowledge", "decision", "working_state", "transcript",
        name="context_type", create_type=False,
    )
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
    bind = op.get_bind()
    exists = bind.execute(sa.text(
        "SELECT 1 FROM document_categories WHERE workspace_id IS NULL AND slug = 'backend-dev'"
    )).first()
    if not exists:
        op.bulk_insert(cats, [{
            "id": uuid.uuid4(), "workspace_id": None, "slug": "backend-dev",
            "name": "Backend Development Spec", "description":
                "Implementation spec for backend work — checked against a required structure.",
            "default_context_type": "durable_knowledge", "sort_order": 6, "is_builtin": True,
        }])


def downgrade() -> None:
    op.drop_table("spec_structure_checks")
    op.execute("DELETE FROM document_categories WHERE workspace_id IS NULL AND slug = 'backend-dev'")
