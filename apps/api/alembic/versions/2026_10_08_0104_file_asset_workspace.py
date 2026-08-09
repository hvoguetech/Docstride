"""file_assets.workspace_id + nullable repository_id — workspace-level files (docs-decoupling).

Files are the last docs leaf still strictly repo-bound. Mirror what 0071 did for folders/documents:
add a nullable ``workspace_id`` and make ``repository_id`` nullable, so a file can live directly in
a workspace folder and surface in the workspace Documents page. Additive + idempotent. No backfill —
existing files keep their repository_id (exactly one of repo/workspace is set).

Revision ID: 0104
Revises: 0103
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0104"
down_revision = "0103"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("file_assets", "workspace_id"):
        op.add_column(
            "file_assets",
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_index("ix_file_assets_workspace_id", "file_assets", ["workspace_id"])
        op.create_foreign_key(
            "fk_file_assets_workspace_id", "file_assets", "workspaces",
            ["workspace_id"], ["id"], ondelete="CASCADE",
        )
    # Files are no longer required to belong to a repo (workspace-scoped files set workspace_id).
    op.alter_column(
        "file_assets", "repository_id",
        existing_type=postgresql.UUID(as_uuid=True), nullable=True,
    )


def downgrade() -> None:
    if _has_column("file_assets", "workspace_id"):
        op.drop_constraint("fk_file_assets_workspace_id", "file_assets", type_="foreignkey")
        op.drop_index("ix_file_assets_workspace_id", table_name="file_assets")
        op.drop_column("file_assets", "workspace_id")
    # Leave repository_id nullable on downgrade (can't safely re-tighten without data guarantees).
