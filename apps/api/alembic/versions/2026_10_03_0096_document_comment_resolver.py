"""document_comments.resolved_by_id + resolved_at — record who resolved a comment (atlas #447).

Additive + idempotent. NULL resolver/resolved_at = never resolved (or unresolved again). Powers
"resolved by <name>" in the aggregated comments view.

Revision ID: 0096
Revises: 0095
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0096"
down_revision = "0095"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("document_comments", "resolved_by_id"):
        op.add_column(
            "document_comments",
            sa.Column("resolved_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_foreign_key(
            "fk_document_comments_resolved_by_id",
            "document_comments",
            "users",
            ["resolved_by_id"],
            ["id"],
            ondelete="SET NULL",
        )
    if not _has_column("document_comments", "resolved_at"):
        op.add_column(
            "document_comments",
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    if _has_column("document_comments", "resolved_at"):
        op.drop_column("document_comments", "resolved_at")
    if _has_column("document_comments", "resolved_by_id"):
        op.drop_constraint("fk_document_comments_resolved_by_id", "document_comments", type_="foreignkey")
        op.drop_column("document_comments", "resolved_by_id")
