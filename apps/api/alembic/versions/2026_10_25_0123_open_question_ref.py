"""Q-N ref for open questions (atlas #612 follow-up).

Adds ``spec_questions.ref`` ('Q-1', 'Q-2', … per document) so questions are first-class, stably
addressable objects that dependency edges + the impact graph bind to. Backfills existing rows
sequentially by created_at within each document (all refs are NULL pre-migration, so the fill is
collision-free). Additive + idempotent.

Revision ID: 0123
Revises: 0122
"""

from alembic import op
import sqlalchemy as sa


revision = "0123"
down_revision = "0122"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table(table):
        return False
    return any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if not _has_column("spec_questions", "ref"):
        op.add_column("spec_questions", sa.Column("ref", sa.String(16), nullable=True))
    op.execute("CREATE INDEX IF NOT EXISTS ix_spec_questions_ref ON spec_questions (ref)")
    # Backfill Q-n per document (only NULLs, so re-runs are no-ops).
    op.execute(
        """
        UPDATE spec_questions sq SET ref = 'Q-' || t.rn
        FROM (
            SELECT id, ROW_NUMBER() OVER (PARTITION BY document_id ORDER BY created_at, id) AS rn
            FROM spec_questions
        ) t
        WHERE sq.id = t.id AND sq.ref IS NULL
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_spec_questions_ref")
    if _has_column("spec_questions", "ref"):
        op.drop_column("spec_questions", "ref")
