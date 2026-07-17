"""Run plans — per-issue working-memory task plan (atlas #259).

One plan per issue: an ordered list of steps (todo|doing|done) the agent maintains. New table,
additive.

Revision ID: 0048
Revises: 0047
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "run_plans",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("issue_id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("updated_by_id", sa.UUID(), nullable=True),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["issue_id"], ["issues.id"],
                                name=op.f("fk_run_plans_issue_id_issues"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_run_plans_repository_id_repositories"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"],
                                name=op.f("fk_run_plans_run_id_agent_runs"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"],
                                name=op.f("fk_run_plans_updated_by_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_plans")),
        sa.UniqueConstraint("issue_id", name="uq_run_plan_issue"),
    )
    op.create_index(op.f("ix_run_plans_id"), "run_plans", ["id"])
    op.create_index(op.f("ix_run_plans_issue_id"), "run_plans", ["issue_id"])
    op.create_index(op.f("ix_run_plans_repository_id"), "run_plans", ["repository_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_run_plans_repository_id"), table_name="run_plans")
    op.drop_index(op.f("ix_run_plans_issue_id"), table_name="run_plans")
    op.drop_index(op.f("ix_run_plans_id"), table_name="run_plans")
    op.drop_table("run_plans")
