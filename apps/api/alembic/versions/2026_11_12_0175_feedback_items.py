"""Feedback items (docs/agent-loop-plan.md, step 5).

* feedback_items — one review remark: what it's about ({artifact_id, ac_id, ac_ref, file, line}, or general),
  the text, a severity (blocker / should / nit), a status (open / addressed / wont_fix / needs_more), the
  round it was given in, and who addressed it in which round with what ({commit, pr, artifact_id, note}).
  ``comment_id`` links an item to the comment it came from (a send-back, or an addressed comment).
* Comments already marked addressed become items (severity ``should``, status ``addressed``), so the
  Feedback card shows them; the comment's addressed mark stays.

Additive.

Revision ID: 0175
Revises: 0174
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "0175"
down_revision = "0174"
branch_labels = None
depends_on = None


def _has_table(t: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(t)


def upgrade() -> None:
    if not _has_table("feedback_items"):
        op.create_table(
            "feedback_items",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("issue_id", UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
            sa.Column("round_id", UUID(as_uuid=True), sa.ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True),
            sa.Column("author_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("about", JSONB(), nullable=True),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("severity", sa.String(16), nullable=False, server_default="should"),
            sa.Column("status", sa.String(16), nullable=False, server_default="open"),
            sa.Column("addressed_in_round_id", UUID(as_uuid=True), sa.ForeignKey("issue_rounds.id", ondelete="SET NULL"),
                      nullable=True),
            sa.Column("addressed_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("addressed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolved_by", JSONB(), nullable=True),
            sa.Column("comment_id", UUID(as_uuid=True), sa.ForeignKey("comments.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_feedback_items_issue_created", "feedback_items", ["issue_id", "created_at"])
        op.create_index("ix_feedback_items_comment_id", "feedback_items", ["comment_id"])
        # Addressed comments → items. The round it was addressed in is the issue's round open at that moment.
        op.execute("""
            INSERT INTO feedback_items (id, issue_id, round_id, author_id, about, body, severity, status,
                                        addressed_in_round_id, addressed_by_id, addressed_at, resolved_by, comment_id,
                                        created_at, updated_at)
            SELECT gen_random_uuid(), c.issue_id, c.round_id, c.author_id, '{"kind": "general"}'::jsonb, c.body,
                   'should', 'addressed',
                   (SELECT r.id FROM issue_rounds r WHERE r.issue_id = c.issue_id AND r.opened_at <= c.addressed_at
                     ORDER BY r.opened_at DESC LIMIT 1),
                   c.addressed_by_id, c.addressed_at, NULL, c.id, c.created_at, c.addressed_at
              FROM comments c
             WHERE c.addressed_at IS NOT NULL AND c.issue_id IS NOT NULL AND COALESCE(c.body, '') <> ''
        """)


def downgrade() -> None:
    if _has_table("feedback_items"):
        op.drop_index("ix_feedback_items_comment_id", table_name="feedback_items")
        op.drop_index("ix_feedback_items_issue_created", table_name="feedback_items")
        op.drop_table("feedback_items")
