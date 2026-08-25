"""agent-driven approval workflows (atlas #680)

Invert #679: an external agent drives the run via MCP; Atlas is the state machine + human authority.
Adds workflow.driver, stage.criteria, stage_result.action, and spec_questions.answered_by_external
(structured attribution for a Slack-relayed answer).

Revision ID: 0149
Revises: 0148
Create Date: 2026-08-25
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0149"
down_revision = "0148"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # awaiting_final_approval (23 chars) overflows the #679 VARCHAR(16) status column → widen it.
    op.alter_column("approval_runs", "status", type_=sa.String(length=32))
    op.add_column("approval_workflows",
                  sa.Column("driver", sa.String(length=16), nullable=False, server_default="agent"))
    op.add_column("approval_stages", sa.Column("criteria", sa.Text(), nullable=True))
    op.add_column("approval_stage_results", sa.Column("action", sa.String(length=16), nullable=True))
    # Structured, upgrade-safe attribution for a human answer relayed by the agent (e.g. from Slack):
    # {"source": "slack", "id": "U123", "label": "Jane – Legal"}. NULL for in-Atlas answers.
    op.add_column("spec_questions", sa.Column("answered_by_external", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("spec_questions", "answered_by_external")
    op.drop_column("approval_stage_results", "action")
    op.drop_column("approval_stages", "criteria")
    op.drop_column("approval_workflows", "driver")
    op.alter_column("approval_runs", "status", type_=sa.String(length=16))
