"""documents.scan_repos — a LIST of repos a spec scans for grounding (atlas #502).

Extends the single scan repo (#501, scan_github_*) to a SET: a spec can attach multiple repos, and a
project-bound spec grounds on the project's repo PLUS these extras. JSONB list of
{owner, repo, github_url, branch}. Nullable + additive + idempotent; the #501 single columns stay as
legacy back-compat (resolve_scan_sources reads them when the list is empty).

Revision ID: 0081
Revises: 0080
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0081"
down_revision = "0080"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("documents", "scan_repos"):
        op.add_column("documents", sa.Column("scan_repos", postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    if _has_column("documents", "scan_repos"):
        op.drop_column("documents", "scan_repos")
