"""Who set an issue's status: a person, an agent or the workflow.

Adds ``issues.status_source`` ("person" | "agent" | "auto"), ``status_set_by_id``, ``status_set_at`` and
``status_note``. Existing issues keep them empty (nothing to show until their status next changes).

Revision ID: 0183
Revises: 0182
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0183"
down_revision = "0182"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("issues", sa.Column("status_source", sa.String(10), nullable=True))
    op.add_column("issues", sa.Column("status_set_by_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("issues", sa.Column("status_set_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("issues", sa.Column("status_note", sa.String(200), nullable=True))
    op.create_foreign_key("fk_issues_status_set_by_id_users", "issues", "users",
                          ["status_set_by_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint("fk_issues_status_set_by_id_users", "issues", type_="foreignkey")
    op.drop_column("issues", "status_note")
    op.drop_column("issues", "status_set_at")
    op.drop_column("issues", "status_set_by_id")
    op.drop_column("issues", "status_source")
