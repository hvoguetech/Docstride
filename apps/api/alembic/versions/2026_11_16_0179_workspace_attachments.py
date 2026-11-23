"""Files on workspace documents' comments (comment box: paste, drop or pick files).

Until now every stored file belonged to a repository. Workspace documents have no repository, so their
comments could not hold files. An attachment may now belong to a workspace instead:

* ``attachments.workspace_id`` (new, nullable, indexed, cascades with the workspace);
* ``attachments.repository_id`` becomes nullable;
* a check keeps at least one of the two set (``ck_attachments_owner``), so no file is ownerless.

Every existing row has a repository, so nothing is rewritten.

Revision ID: 0179
Revises: 0178
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0179"
down_revision = "0178"
branch_labels = None
depends_on = None


def _has_column(t: str, c: str) -> bool:
    return c in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(t)}


def _has_check(t: str, name: str) -> bool:
    return name in {c["name"] for c in sa.inspect(op.get_bind()).get_check_constraints(t)}


def upgrade() -> None:
    if not _has_column("attachments", "workspace_id"):
        op.add_column("attachments", sa.Column(
            "workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True))
        op.create_index("ix_attachments_workspace_id", "attachments", ["workspace_id"])
    op.alter_column("attachments", "repository_id", existing_type=UUID(as_uuid=True), nullable=True)
    if not _has_check("attachments", "ck_attachments_owner"):
        op.create_check_constraint(
            "ck_attachments_owner", "attachments", "repository_id IS NOT NULL OR workspace_id IS NOT NULL")


def downgrade() -> None:
    # Files that belong only to a workspace have nowhere to live in the old shape; their rows go.
    op.execute("DELETE FROM attachments WHERE repository_id IS NULL")
    if _has_check("attachments", "ck_attachments_owner"):
        op.drop_constraint("ck_attachments_owner", "attachments", type_="check")
    op.alter_column("attachments", "repository_id", existing_type=UUID(as_uuid=True), nullable=False)
    if _has_column("attachments", "workspace_id"):
        op.drop_index("ix_attachments_workspace_id", table_name="attachments")
        op.drop_column("attachments", "workspace_id")
