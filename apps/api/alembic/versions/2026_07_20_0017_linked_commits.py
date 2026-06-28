"""Linked commits (issue↔commit links), the commit-level analogue of linked_pull_requests.

Revision ID: 0017
Revises: 0016
"""

from alembic import op
import sqlalchemy as sa


revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "linked_commits",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("issue_id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("commit_sha", sa.String(length=64), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("author", sa.String(length=255), nullable=True),
        sa.Column("commit_url", sa.String(length=500), nullable=True),
        sa.Column("branch", sa.String(length=255), nullable=True),
        sa.Column("pr_number", sa.Integer(), nullable=True),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["issue_id"], ["issues.id"],
                                name=op.f("fk_linked_commits_issue_id_issues"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_linked_commits_repository_id_repositories"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_linked_commits")),
        sa.UniqueConstraint("issue_id", "commit_sha", name="uq_linked_commit_issue_sha"),
    )
    op.create_index(op.f("ix_linked_commits_id"), "linked_commits", ["id"])
    op.create_index(op.f("ix_linked_commits_issue_id"), "linked_commits", ["issue_id"])
    op.create_index(op.f("ix_linked_commits_repository_id"), "linked_commits", ["repository_id"])
    op.create_index(op.f("ix_linked_commits_commit_sha"), "linked_commits", ["commit_sha"])


def downgrade() -> None:
    op.drop_table("linked_commits")
