"""documents.scan_github_* — a per-spec repo to SCAN for grounding, independent of the owning project.

Decouples "the repo the spec-writer VM clones + reads for grounding" from "the project the spec is
filed under" (atlas #501). A workspace-level (project-less) spec can now attach a GitHub repo purely
as a read-only grounding source — no project is created. All nullable + additive + idempotent.

Revision ID: 0080
Revises: 0079
"""

from alembic import op
import sqlalchemy as sa


revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None

_COLS = ("scan_github_url", "scan_github_owner", "scan_github_repo", "scan_github_branch")


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    for col in _COLS:
        if not _has_column("documents", col):
            op.add_column("documents", sa.Column(col, sa.String(length=512), nullable=True))


def downgrade() -> None:
    for col in reversed(_COLS):
        if _has_column("documents", col):
            op.drop_column("documents", col)
