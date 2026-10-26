"""attachments.kind — attach a document (version-pinned) or a link, not just an uploaded file.

* kind: file (default, today's uploads) | document | link
* document_id + revision_number: a version-pinned document card (kind=document)
* url + title: an external link card (kind=link); title also labels document cards
* blob_key becomes nullable (documents/links have no blob)

Additive + idempotent.

Revision ID: 0161
Revises: 0160
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0161"
down_revision = "0160"
branch_labels = None
depends_on = None


def _has_column(t: str, c: str) -> bool:
    return any(col["name"] == c for col in sa.inspect(op.get_bind()).get_columns(t))


def upgrade() -> None:
    if not _has_column("attachments", "kind"):
        op.add_column("attachments", sa.Column("kind", sa.String(16), nullable=False, server_default="file"))
    if not _has_column("attachments", "document_id"):
        op.add_column("attachments", sa.Column("document_id", UUID(as_uuid=True),
                                               sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True))
    if not _has_column("attachments", "revision_number"):
        op.add_column("attachments", sa.Column("revision_number", sa.Integer, nullable=True))
    if not _has_column("attachments", "url"):
        op.add_column("attachments", sa.Column("url", sa.Text, nullable=True))
    if not _has_column("attachments", "title"):
        op.add_column("attachments", sa.Column("title", sa.String(512), nullable=True))
    op.alter_column("attachments", "blob_key", existing_type=sa.String(1024), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM attachments WHERE blob_key IS NULL")
    op.alter_column("attachments", "blob_key", existing_type=sa.String(1024), nullable=False)
    for c in ("title", "url", "revision_number", "document_id", "kind"):
        if _has_column("attachments", c):
            op.drop_column("attachments", c)
