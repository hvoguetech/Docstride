"""session_messages — shared, persisted spec-session conversation (atlas #464 P2).

Every participant viewing a spec sees the same conversation; turns are stored here and fanned
out live over the run_stream broker. Additive + idempotent.

Revision ID: 0075
Revises: 0074
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("session_messages"):
        return
    op.create_table(
        "session_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("author_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("meta", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_session_messages_document_id", "session_messages", ["document_id"])
    op.create_index("ix_session_messages_doc_created", "session_messages", ["document_id", "created_at"])


def downgrade() -> None:
    if _has_table("session_messages"):
        op.drop_table("session_messages")
