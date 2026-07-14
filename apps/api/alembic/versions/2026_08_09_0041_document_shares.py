"""Add document_shares — per-document / per-folder viewer|editor grants (atlas #259).

A grant gives one user read (viewer) or edit (editor) access to a document, or to a folder
(cascading to its docs), layered on repo/workspace RBAC. Exactly one of document_id/folder_id
is set. Purely additive; created idempotently so it's safe on the adopted prod DB.

Revision ID: 0041
Revises: 0040
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("document_shares"):
        return
    op.create_table(
        "document_shares",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("document_id", UUID(as_uuid=True),
                  sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=True, index=True),
        sa.Column("folder_id", UUID(as_uuid=True),
                  sa.ForeignKey("folders.id", ondelete="CASCADE"), nullable=True, index=True),
        sa.Column("user_id", UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("granted_by", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("document_id", "user_id", name="uq_docshare_doc_user"),
        sa.UniqueConstraint("folder_id", "user_id", name="uq_docshare_folder_user"),
        sa.CheckConstraint("(document_id IS NOT NULL) != (folder_id IS NOT NULL)",
                           name="ck_docshare_one_target"),
    )
    op.create_index("ix_docshare_user", "document_shares", ["user_id"])


def downgrade() -> None:
    if _has_table("document_shares"):
        op.drop_table("document_shares")
