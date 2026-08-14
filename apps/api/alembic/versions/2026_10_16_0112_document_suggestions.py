"""Document suggestions — track-changes for PRDs (collaborative PRD, atlas #600).

Adds a ``document_suggestions`` table: a collaborator's proposed edit to an anchored line
span, pending until a human editor accepts (splices it into a new revision) or rejects it.

Revision ID: 0112
Revises: 0111
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0112"
down_revision = "0111"
branch_labels = None
depends_on = None


def _has_table(table: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table)


def upgrade() -> None:
    if not _has_table("document_suggestions"):
        op.create_table(
            "document_suggestions",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("author_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("status", sa.String(length=12), nullable=False, server_default="pending"),
            sa.Column("line_start", sa.Integer(), nullable=True),
            sa.Column("line_end", sa.Integer(), nullable=True),
            sa.Column("anchor_text", sa.Text(), nullable=True),
            sa.Column("proposed_text", sa.Text(), nullable=False),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("revision_number", sa.Integer(), nullable=True),
            sa.Column("resolved_by_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("applied_revision_number", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["author_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["resolved_by_id"], ["users.id"]),
        )
        op.create_index("ix_document_suggestions_document_id", "document_suggestions", ["document_id"])
        op.create_index("ix_document_suggestions_author_id", "document_suggestions", ["author_id"])


def downgrade() -> None:
    if _has_table("document_suggestions"):
        op.drop_table("document_suggestions")
