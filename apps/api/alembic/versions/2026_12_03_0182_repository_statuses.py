"""Repository statuses: per-repository issue statuses and board columns.

Adds ``repository_statuses``. Rows for the six predefined statuses (To do, In progress, Waiting, Blocked,
Dev done, Closed) are created the first time a repository's statuses are read, so nothing is backfilled
here. ``issues.status`` is unchanged: it already stores the status key.

Revision ID: 0182
Revises: 0181
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0182"
down_revision = "0181"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "repository_statuses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("repository_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(20), nullable=False),
        sa.Column("label", sa.String(40), nullable=False),
        sa.Column("color", sa.String(12), nullable=False, server_default="grey"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("predefined", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("repository_id", "key", name="uq_repository_statuses_repo_key"),
    )
    op.create_index(op.f("ix_repository_statuses_repository_id"), "repository_statuses", ["repository_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_repository_statuses_repository_id"), table_name="repository_statuses")
    op.drop_table("repository_statuses")
