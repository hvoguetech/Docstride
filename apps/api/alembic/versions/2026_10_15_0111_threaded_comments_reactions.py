"""Threaded comments + reactions (collaborative PRD, atlas #599).

Adds ``document_comments.parent_comment_id`` (self-FK for replies) and a
``document_comment_reactions`` table (one row per comment/user/emoji).

Revision ID: 0111
Revises: 0110
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0111"
down_revision = "0110"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def _has_table(table: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table)


def upgrade() -> None:
    if not _has_column("document_comments", "parent_comment_id"):
        op.add_column(
            "document_comments",
            sa.Column("parent_comment_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_index("ix_document_comments_parent_comment_id", "document_comments",
                        ["parent_comment_id"])
        op.create_foreign_key(
            "fk_document_comments_parent", "document_comments", "document_comments",
            ["parent_comment_id"], ["id"], ondelete="CASCADE",
        )
    if not _has_table("document_comment_reactions"):
        op.create_table(
            "document_comment_reactions",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("comment_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("emoji", sa.String(length=16), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["comment_id"], ["document_comments.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.UniqueConstraint("comment_id", "user_id", "emoji", name="uq_doc_comment_reaction"),
        )
        op.create_index("ix_document_comment_reactions_comment_id", "document_comment_reactions",
                        ["comment_id"])


def downgrade() -> None:
    if _has_table("document_comment_reactions"):
        op.drop_table("document_comment_reactions")
    if _has_column("document_comments", "parent_comment_id"):
        op.drop_constraint("fk_document_comments_parent", "document_comments", type_="foreignkey")
        op.drop_index("ix_document_comments_parent_comment_id", table_name="document_comments")
        op.drop_column("document_comments", "parent_comment_id")
