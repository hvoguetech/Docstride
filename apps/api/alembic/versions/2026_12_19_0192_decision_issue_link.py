"""Link decisions to the issue they were made on.

A person answering an agent's question on an issue is a decision about that issue, but it only
lived as a question/answer comment pair: the ``decisions`` table (Governance digest, decision
graph) never saw it and had no way to say which issue a decision belongs to. This adds a nullable
``decisions.issue_id`` (SET NULL, so deleting an issue keeps the decision record) and the
``issue_question`` source is written by ``decision_capture.record_issue_question_decision``.

Revision ID: 0192
Revises: 0191
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0192"
down_revision = "0191"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "decisions",
        sa.Column("issue_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_decisions_issue_id", "decisions", "issues", ["issue_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index("ix_decisions_issue_id", "decisions", ["issue_id"])


def downgrade() -> None:
    op.drop_index("ix_decisions_issue_id", table_name="decisions")
    op.drop_constraint("fk_decisions_issue_id", "decisions", type_="foreignkey")
    op.drop_column("decisions", "issue_id")
