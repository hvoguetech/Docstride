"""chat session ↔ product — scope a Builder chat to a Product so replies ground on its Product Model
(atlas — Flow 2 / enhance, chat-enhancements #1).

``chat_sessions.product_id`` → products.id (SET NULL if the product is removed). Nullable + additive +
idempotent: existing (workspace/repo/doc-scoped) chats are unaffected.

Revision ID: 0140
Revises: 0139
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0140"
down_revision = "0139"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns("chat_sessions")}
    if "product_id" not in cols:
        op.add_column("chat_sessions", sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=True))
        op.create_index("ix_chat_sessions_product_id", "chat_sessions", ["product_id"])
        op.create_foreign_key(
            "fk_chat_sessions_product_id", "chat_sessions", "products",
            ["product_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint("fk_chat_sessions_product_id", "chat_sessions", type_="foreignkey")
    op.drop_index("ix_chat_sessions_product_id", table_name="chat_sessions")
    op.drop_column("chat_sessions", "product_id")
