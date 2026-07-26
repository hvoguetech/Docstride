"""folders.workspace_id + nullable repository_id — workspace-level folders (atlas #421/#422).

Docs decoupling P1: a folder can live directly under a workspace (project-independent). Also
backfills workspace_id on folders + documents from their repo's workspace. Additive, idempotent.

Renumbered 0068→0071 to chain on top of the mainline head (0070 document_grounding) — the
original 0068 revision id collided with 0068 spec_section_nesting on the mainline/prod lineage.

Revision ID: 0071
Revises: 0070
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("folders", "workspace_id"):
        op.add_column(
            "folders",
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        op.create_index("ix_folders_workspace_id", "folders", ["workspace_id"])
        op.create_foreign_key(
            "fk_folders_workspace_id", "folders", "workspaces",
            ["workspace_id"], ["id"], ondelete="CASCADE",
        )
    # Folders are no longer required to belong to a repo.
    op.alter_column("folders", "repository_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True)
    # Backfill workspace_id from each folder's / doc's repo (hard cutover: workspace becomes home).
    op.execute(
        "UPDATE folders f SET workspace_id = r.workspace_id "
        "FROM repositories r WHERE f.repository_id = r.id AND f.workspace_id IS NULL"
    )
    op.execute(
        "UPDATE documents d SET workspace_id = r.workspace_id "
        "FROM repositories r WHERE d.repository_id = r.id AND d.workspace_id IS NULL"
    )


def downgrade() -> None:
    if _has_column("folders", "workspace_id"):
        op.drop_constraint("fk_folders_workspace_id", "folders", type_="foreignkey")
        op.drop_index("ix_folders_workspace_id", table_name="folders")
        op.drop_column("folders", "workspace_id")
