"""spec_questions.applied_at + applied_revision_id — track refine-from-answers (atlas #263).

Additive + idempotent. NULL = the answer hasn't been folded into the spec yet (the clarifying-
questions panel still offers "Refine spec"). A true record, replacing the answered_at-vs-revision
timestamp proxy that unrelated revisions could fool.

Revision ID: 0097
Revises: 0096
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0097"
down_revision = "0096"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("spec_questions", "applied_at"):
        op.add_column(
            "spec_questions",
            sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        )
    if not _has_column("spec_questions", "applied_revision_id"):
        op.add_column(
            "spec_questions",
            sa.Column("applied_revision_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_foreign_key(
            "fk_spec_questions_applied_revision_id",
            "spec_questions",
            "document_revisions",
            ["applied_revision_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    if _has_column("spec_questions", "applied_revision_id"):
        op.drop_constraint("fk_spec_questions_applied_revision_id", "spec_questions", type_="foreignkey")
        op.drop_column("spec_questions", "applied_revision_id")
    if _has_column("spec_questions", "applied_at"):
        op.drop_column("spec_questions", "applied_at")
