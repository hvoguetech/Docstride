"""Session carryover — per-issue running memory (atlas #198).

An agent writes a short carryover (summary + next_steps) at handoff; the latest for an issue
is surfaced into the next session's context. Informational, repo-scoped, best-effort.

Revision ID: 0037
Revises: 0036
"""

from alembic import op
import sqlalchemy as sa


revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "issue_carryovers",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("issue_id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("author_id", sa.UUID(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("next_steps", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["issue_id"], ["issues.id"],
                                name=op.f("fk_issue_carryovers_issue_id_issues"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_issue_carryovers_repository_id_repositories"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"],
                                name=op.f("fk_issue_carryovers_run_id_agent_runs"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"],
                                name=op.f("fk_issue_carryovers_author_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_issue_carryovers")),
    )
    op.create_index(op.f("ix_issue_carryovers_id"), "issue_carryovers", ["id"])
    op.create_index(op.f("ix_issue_carryovers_issue_id"), "issue_carryovers", ["issue_id"])
    op.create_index(op.f("ix_issue_carryovers_repository_id"), "issue_carryovers", ["repository_id"])
    op.create_index("ix_issue_carryovers_issue_created", "issue_carryovers", ["issue_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_issue_carryovers_issue_created", table_name="issue_carryovers")
    op.drop_index(op.f("ix_issue_carryovers_repository_id"), table_name="issue_carryovers")
    op.drop_index(op.f("ix_issue_carryovers_issue_id"), table_name="issue_carryovers")
    op.drop_index(op.f("ix_issue_carryovers_id"), table_name="issue_carryovers")
    op.drop_table("issue_carryovers")
