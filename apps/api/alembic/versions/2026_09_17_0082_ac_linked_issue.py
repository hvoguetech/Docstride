"""acceptance_criteria.linked_issue_id — AC-level implementing issue (atlas #361).

Overrides the section's linked issue for a single clause, so one section's ACs can be
attributed to different issues — a release can then express "satisfies AC-5, AC-6 but not
AC-7" precisely. Additive + idempotent; NULL = inherit the section's linked_issue_id.

Revision ID: 0082
Revises: 0081
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("acceptance_criteria", "linked_issue_id"):
        op.add_column(
            "acceptance_criteria",
            sa.Column("linked_issue_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_foreign_key(
            "fk_acceptance_criteria_linked_issue_id",
            "acceptance_criteria",
            "issues",
            ["linked_issue_id"],
            ["id"],
            ondelete="SET NULL",
        )
        op.create_index(
            "ix_acceptance_criteria_linked_issue_id",
            "acceptance_criteria",
            ["linked_issue_id"],
        )


def downgrade() -> None:
    if _has_column("acceptance_criteria", "linked_issue_id"):
        op.drop_index("ix_acceptance_criteria_linked_issue_id", table_name="acceptance_criteria")
        op.drop_constraint("fk_acceptance_criteria_linked_issue_id", "acceptance_criteria", type_="foreignkey")
        op.drop_column("acceptance_criteria", "linked_issue_id")
