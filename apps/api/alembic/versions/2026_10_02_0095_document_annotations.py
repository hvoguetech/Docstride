"""Document annotations (atlas #540) — highlight-to-issue span anchors.

Additive: a ``document_annotations`` table (character-offset + text-quote span anchor over a
document revision) plus a nullable ``annotation_id`` on ``issue_documents`` so an issue↔doc link can
be scoped to a highlighted span. NULL annotation_id preserves today's whole-doc link semantics.

Revision ID: 0095
Revises: 0094
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0095"
down_revision = "0094"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_annotations",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("document_id", UUID(as_uuid=True),
                  sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("workspace_id", UUID(as_uuid=True),
                  sa.ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("revision_id", UUID(as_uuid=True),
                  sa.ForeignKey("document_revisions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("from_pos", sa.Integer(), nullable=False),
        sa.Column("to_pos", sa.Integer(), nullable=False),
        sa.Column("quoted_text", sa.Text(), nullable=False),
        sa.Column("prefix", sa.String(length=200), nullable=True),
        sa.Column("suffix", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
        sa.Column("created_by_id", UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_document_annotations_status", "document_annotations", ["status"])

    op.add_column(
        "issue_documents",
        sa.Column("annotation_id", UUID(as_uuid=True),
                  sa.ForeignKey("document_annotations.id", ondelete="SET NULL"), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("issue_documents", "annotation_id")
    op.drop_index("ix_document_annotations_status", table_name="document_annotations")
    op.drop_table("document_annotations")
