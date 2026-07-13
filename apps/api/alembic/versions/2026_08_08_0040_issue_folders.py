"""Add issue_folders join table — attach a whole folder to an issue (atlas #255).

Dynamic link: one row per (issue, folder); the issue's docs resolve recursively from attached
folders at read time. Purely additive; created idempotently so it's safe on the adopted prod DB.

Revision ID: 0040
Revises: 0039
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("issue_folders"):
        return
    op.create_table(
        "issue_folders",
        sa.Column("issue_id", UUID(as_uuid=True),
                  sa.ForeignKey("issues.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("folder_id", UUID(as_uuid=True),
                  sa.ForeignKey("folders.id", ondelete="CASCADE"), primary_key=True),
    )


def downgrade() -> None:
    if _has_table("issue_folders"):
        op.drop_table("issue_folders")
