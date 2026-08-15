"""First-class open questions: §15 classification taxonomy (atlas #612).

Adds ``spec_questions.classification`` — the epistemic taxonomy of a clarifying/open question:
known | inferred | unknown | needs_decision. Feeds readiness (unknown + needs_decision are gaps;
needs_decision blocks) and the impact-graph feed Semantica indexes. Additive + idempotent.

Revision ID: 0122
Revises: 0121
"""

from alembic import op
import sqlalchemy as sa


revision = "0122"
down_revision = "0121"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table(table):
        return False
    return any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if _has_column("spec_questions", "classification"):
        return
    op.add_column(
        "spec_questions",
        sa.Column("classification", sa.String(16), nullable=False, server_default="unknown"),
    )


def downgrade() -> None:
    if _has_column("spec_questions", "classification"):
        op.drop_column("spec_questions", "classification")
