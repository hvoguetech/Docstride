"""issues.plan_written_by_id — who wrote the issue's current plan (a person or an agent).

Either can write or revise the plan; step status updates don't change the author. The issue page
shows "Plan by <name> (person|agent)".

Revision ID: 0165
Revises: 0164
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0165"
down_revision = "0164"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("issues")}
    if "plan_written_by_id" not in cols:
        op.add_column("issues", sa.Column("plan_written_by_id", UUID(as_uuid=True),
                                          sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
        # Existing plans: whoever last touched them is the best guess at the author.
        op.execute("UPDATE issues SET plan_written_by_id = plan_updated_by_id WHERE plan_version > 0")


def downgrade() -> None:
    op.drop_column("issues", "plan_written_by_id")
