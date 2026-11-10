"""A plan per round (docs/agent-loop-plan.md, closing the remaining gaps — step 4).

``issue_rounds.plan_snapshot`` keeps the issue's plan as it stood when the round ended: each step's title,
detail and status plus the done / total counts. The live plan carries only what is still to do into the
next round; the finished steps live on here. NULL for a round with no plan, and for every round that
ended before this migration — no plan is guessed for those.

Additive: one nullable column, no rows touched.

Revision ID: 0178
Revises: 0177
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0178"
down_revision = "0177"
branch_labels = None
depends_on = None


def _has_column(t: str, c: str) -> bool:
    return c in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(t)}


def upgrade() -> None:
    if not _has_column("issue_rounds", "plan_snapshot"):
        op.add_column("issue_rounds", sa.Column("plan_snapshot", JSONB(), nullable=True))


def downgrade() -> None:
    if _has_column("issue_rounds", "plan_snapshot"):
        op.drop_column("issue_rounds", "plan_snapshot")
