"""rich_kg_scans — the last saved rich-KG scan per (workspace, folder) (atlas #669).

Persist the folder-level typed entity/relation extraction so it stays shown until an explicit re-scan.
Additive + idempotent.

Revision ID: 0142
Revises: 0141
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0142"
down_revision = "0141"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("rich_kg_scans"):
        op.create_table(
            "rich_kg_scans",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("folder_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("folders.id", ondelete="CASCADE"), nullable=False),
            sa.Column("result", postgresql.JSONB(), nullable=True),
            sa.Column("entity_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("relation_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("doc_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("ran_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("ran_by", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.UniqueConstraint("workspace_id", "folder_id", name="uq_rich_kg_scans_ws_folder"),
        )
        op.create_index("ix_rich_kg_scans_ws_folder", "rich_kg_scans", ["workspace_id", "folder_id"])


def downgrade() -> None:
    op.drop_index("ix_rich_kg_scans_ws_folder", table_name="rich_kg_scans")
    op.drop_table("rich_kg_scans")
