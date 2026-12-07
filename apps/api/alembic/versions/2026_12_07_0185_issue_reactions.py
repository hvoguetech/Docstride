"""Emoji reactions on issues.

Adds ``issue_reactions`` (issue, person, emoji; one row each).

Revision ID: 0185
Revises: 0184
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0185"
down_revision = "0184"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "issue_reactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("issue_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("emoji", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("issue_id", "user_id", "emoji", name="uq_issue_reactions_issue_user_emoji"),
    )
    op.create_index(op.f("ix_issue_reactions_issue_id"), "issue_reactions", ["issue_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_issue_reactions_issue_id"), table_name="issue_reactions")
    op.drop_table("issue_reactions")
