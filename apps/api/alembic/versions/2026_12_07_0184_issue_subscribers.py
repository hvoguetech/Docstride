"""Issue subscribers: who is told about changes to an issue.

Adds ``issue_subscribers`` (issue, user, why they're subscribed, who added them). Existing issues start
with their author and assignees subscribed, so people keep hearing about the issues they're already on.

Revision ID: 0184
Revises: 0183
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0184"
down_revision = "0183"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "issue_subscribers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("issue_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("reason", sa.String(12), nullable=False, server_default="manual"),
        sa.Column("added_by_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("issue_id", "user_id", name="uq_issue_subscribers_issue_user"),
    )
    op.create_index(op.f("ix_issue_subscribers_issue_id"), "issue_subscribers", ["issue_id"])
    op.create_index(op.f("ix_issue_subscribers_user_id"), "issue_subscribers", ["user_id"])
    # Existing issues: their author and (human) assignees are subscribed.
    op.execute("""
        INSERT INTO issue_subscribers (id, issue_id, user_id, reason)
        SELECT gen_random_uuid(), i.id, i.author_id, 'creator'
        FROM issues i JOIN users u ON u.id = i.author_id
        WHERE u.user_type <> 'agent'
        ON CONFLICT DO NOTHING
    """)
    op.execute("""
        INSERT INTO issue_subscribers (id, issue_id, user_id, reason)
        SELECT gen_random_uuid(), ia.issue_id, ia.assignee_id, 'assignee'
        FROM issue_assignees ia JOIN users u ON u.id = ia.assignee_id
        WHERE u.user_type <> 'agent'
        ON CONFLICT DO NOTHING
    """)


def downgrade() -> None:
    op.drop_index(op.f("ix_issue_subscribers_user_id"), table_name="issue_subscribers")
    op.drop_index(op.f("ix_issue_subscribers_issue_id"), table_name="issue_subscribers")
    op.drop_table("issue_subscribers")
