"""Backfill documents.workspace_id from the doc's repository (docs-decoupling cutover).

Docs are now surfaced through the workspace Documents page, which filters on
``documents.workspace_id``. Repo-bound docs created with the default ``scope="repo"`` had
``workspace_id = NULL`` and were therefore invisible/unopenable there. Stamp the repo's
workspace onto every repo-bound doc that's missing it, so the workspace reader can show and
open them (repo access already grants the FGA document `viewer` via `reader from repository`).

Data-only, idempotent (only touches rows where workspace_id IS NULL and the repo has a
workspace). Additive; safe to re-run.

Revision ID: 0102
Revises: 0101
"""

from alembic import op


revision = "0102"
down_revision = "0101"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE documents AS d
        SET workspace_id = r.workspace_id
        FROM repositories AS r
        WHERE d.repository_id = r.id
          AND d.workspace_id IS NULL
          AND r.workspace_id IS NOT NULL
        """
    )


def downgrade() -> None:
    # No-op: we can't distinguish backfilled rows from ones that always carried workspace_id,
    # and clearing them would re-hide docs. Leaving the column populated is harmless.
    pass
