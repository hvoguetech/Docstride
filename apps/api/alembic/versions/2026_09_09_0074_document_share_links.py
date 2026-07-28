"""document_share_links — secret, revocable share links that grant viewer on open (atlas #272).

A share link is a capability token for a document: any signed-in user who opens it is granted
viewer access (claim-on-open), much like a doc share link. Additive + idempotent.

Revision ID: 0074
Revises: 0073
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("document_share_links"):
        return
    op.create_table(
        "document_share_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("token", sa.String(length=64), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False, server_default="viewer"),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.UniqueConstraint("token", name="uq_doc_share_links_token"),
    )
    op.create_index("ix_document_share_links_document_id", "document_share_links", ["document_id"])
    op.create_index("ix_document_share_links_token", "document_share_links", ["token"])
    op.create_index("ix_doc_share_links_doc_active", "document_share_links", ["document_id", "revoked_at"])


def downgrade() -> None:
    if _has_table("document_share_links"):
        op.drop_table("document_share_links")
