"""spec_chat_sessions — per-document agent chat continuity: warm VM + SDK session id (atlas #481).

Holds the agentic spec chat's execution continuity (which Freestyle VM + Claude Agent SDK session to
resume) per document, so follow-up turns continue the same session instead of starting cold. Additive
+ idempotent; a cache/pointer, not a source of truth.

Revision ID: 0077
Revises: 0076
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("spec_chat_sessions"):
        return
    op.create_table(
        "spec_chat_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("vm_id", sa.String(length=128), nullable=True),
        sa.Column("sdk_session_id", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("document_id", name="uq_spec_chat_sessions_document_id"),
    )


def downgrade() -> None:
    if _has_table("spec_chat_sessions"):
        op.drop_table("spec_chat_sessions")
