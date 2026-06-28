"""Unique (issue_id, github_pr_number) on linked_pull_requests.

A PR links to an issue at most once; the link endpoint upserts on this pair. Existing
duplicates (if any) are collapsed to the earliest row before the constraint is added.

Revision ID: 0015
Revises: 0014
"""

from alembic import op


revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Collapse pre-existing duplicates, keeping the earliest row per (issue, pr).
    op.execute(
        """
        DELETE FROM linked_pull_requests
        WHERE id IN (
            SELECT id FROM (
                SELECT id, ROW_NUMBER() OVER (
                    PARTITION BY issue_id, github_pr_number
                    ORDER BY created_at, id
                ) AS rn
                FROM linked_pull_requests
            ) ranked
            WHERE ranked.rn > 1
        )
        """
    )
    op.create_unique_constraint(
        "uq_linked_pr_issue_number", "linked_pull_requests",
        ["issue_id", "github_pr_number"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_linked_pr_issue_number", "linked_pull_requests", type_="unique")
