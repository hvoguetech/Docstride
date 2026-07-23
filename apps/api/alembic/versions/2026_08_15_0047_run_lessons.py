"""Run lessons — reflection memory store (atlas #259).

Agent-drafted lessons distilled from a run's trace by the reflection engine; proposed until a
human promotes them, then surfaced advisorily into future runs' context. New table, additive.

Revision ID: 0047
Revises: 0046
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "run_lessons",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("source_run_id", sa.UUID(), nullable=True),
        sa.Column("issue_id", sa.UUID(), nullable=True),
        sa.Column("reviewed_by_id", sa.UUID(), nullable=True),
        sa.Column("lesson", sa.Text(), nullable=False),
        sa.Column("trigger", sa.Text(), nullable=True),
        sa.Column("scope_kind", sa.String(length=16), nullable=False, server_default="repo"),
        sa.Column("scope_value", sa.String(length=80), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="proposed"),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_run_lessons_repository_id_repositories"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_run_lessons_workspace_id_workspaces"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["source_run_id"], ["agent_runs.id"],
                                name=op.f("fk_run_lessons_source_run_id_agent_runs"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["issue_id"], ["issues.id"],
                                name=op.f("fk_run_lessons_issue_id_issues"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reviewed_by_id"], ["users.id"],
                                name=op.f("fk_run_lessons_reviewed_by_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_lessons")),
    )
    op.create_index(op.f("ix_run_lessons_id"), "run_lessons", ["id"])
    op.create_index(op.f("ix_run_lessons_repository_id"), "run_lessons", ["repository_id"])
    op.create_index(op.f("ix_run_lessons_issue_id"), "run_lessons", ["issue_id"])
    op.create_index(op.f("ix_run_lessons_status"), "run_lessons", ["status"])
    op.create_index("ix_run_lessons_repo_status", "run_lessons", ["repository_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_run_lessons_repo_status", table_name="run_lessons")
    op.drop_index(op.f("ix_run_lessons_status"), table_name="run_lessons")
    op.drop_index(op.f("ix_run_lessons_issue_id"), table_name="run_lessons")
    op.drop_index(op.f("ix_run_lessons_repository_id"), table_name="run_lessons")
    op.drop_index(op.f("ix_run_lessons_id"), table_name="run_lessons")
    op.drop_table("run_lessons")
