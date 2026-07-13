"""Add sprint fields to milestones (start_date + is_sprint).

Lets a milestone double as a time-boxed sprint/iteration without a separate table:
start_date + due_date define the sprint window; is_sprint flags it as a sprint.

Revision ID: 0029
Revises: 0028
"""

from alembic import op
import sqlalchemy as sa


revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "milestones",
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "milestones",
        sa.Column(
            "is_sprint",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("milestones", "is_sprint")
    op.drop_column("milestones", "start_date")
