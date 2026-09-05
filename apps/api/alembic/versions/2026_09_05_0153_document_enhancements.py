"""document enhancements — change requests against the master copy (atlas #110)

Instead of forking a new version for every proposal, a change is filed as an *enhancement* attached to
the document. The API classifies it against the master (additive vs. modifying an existing section) and,
on accept, splices it into the master as one new revision — so there is always exactly one true master
copy, with every accepted enhancement linked to the sections it authored.

Revision ID: 0153
Revises: 0152
Create Date: 2026-09-05
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0153"
down_revision = "0152"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_enhancements",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("document_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("proposed_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("target_section_key", sa.String(length=255), nullable=True),
        sa.Column("removed_sections", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column("kind", sa.String(length=16), nullable=True),
        sa.Column("impact", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("impacted_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("base_revision_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("document_revisions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("base_revision_number", sa.Integer(), nullable=True),
        sa.Column("applied_revision_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("document_revisions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("applied_revision_number", sa.Integer(), nullable=True),
        sa.Column("author_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("decided_by_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("document_id", "number", name="uq_document_enhancement_number"),
    )
    op.create_index("ix_document_enhancements_id", "document_enhancements", ["id"])
    op.create_index("ix_document_enhancements_document_id", "document_enhancements", ["document_id"])
    op.create_index("ix_document_enhancements_status", "document_enhancements", ["status"])
    op.create_index("ix_document_enhancements_kind", "document_enhancements", ["kind"])
    op.create_index("ix_document_enhancements_author_id", "document_enhancements", ["author_id"])


def downgrade() -> None:
    op.drop_index("ix_document_enhancements_author_id", table_name="document_enhancements")
    op.drop_index("ix_document_enhancements_kind", table_name="document_enhancements")
    op.drop_index("ix_document_enhancements_status", table_name="document_enhancements")
    op.drop_index("ix_document_enhancements_document_id", table_name="document_enhancements")
    op.drop_index("ix_document_enhancements_id", table_name="document_enhancements")
    op.drop_table("document_enhancements")
