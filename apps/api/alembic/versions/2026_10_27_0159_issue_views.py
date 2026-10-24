"""issue_views — when each user last opened each issue (server-side "last visited").

Baseline for the issue page's "what changed since you last viewed" banner, which previously kept
this in browser localStorage (lost across browsers/devices). One row per (user, issue), upserted on
each visit. Additive + idempotent.

Revision ID: 0159
Revises: 0158
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0159"
down_revision = "0158"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("issue_views"):
        op.create_table(
            "issue_views",
            sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("issue_id", UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("last_viewed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
    op.execute("CREATE INDEX IF NOT EXISTS ix_issue_views_issue_id ON issue_views (issue_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS issue_views")
