"""Spec question MCQ options — clarifying questions as multiple-choice (atlas #310).

Adds ``options`` (JSON list of answer choices the drafting agent proposed) and ``multi`` (may
pick several) to spec_questions, so the answer UI can render Claude-Code-style MCQ with an
"Other" free-text fallback. Additive with safe server defaults ([] / false).

Revision ID: 0050
Revises: 0049
"""

from alembic import op
import sqlalchemy as sa


revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "spec_questions",
        sa.Column("options", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "spec_questions",
        sa.Column("multi", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("spec_questions", "multi")
    op.drop_column("spec_questions", "options")
