"""approval journey: actor + external-answerer on stage results (atlas #682)

Records WHO did each timeline step (created_by_id for a user, actor_label for an external answerer
relayed by the agent, e.g. Slack) so the document approval journey is complete + attributed. The
'start' / 'answer' / 'approve' timeline entries are new rows (no schema change beyond these columns).

Revision ID: 0150
Revises: 0149
Create Date: 2026-08-27
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0150"
down_revision = "0149"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("approval_stage_results",
                  sa.Column("created_by_id", UUID(as_uuid=True),
                            sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
    op.add_column("approval_stage_results", sa.Column("actor_label", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("approval_stage_results", "actor_label")
    op.drop_column("approval_stage_results", "created_by_id")
