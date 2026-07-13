"""@mentions — store resolved @username mentions across comments & bodies (atlas #149).

Backs the mention inbox (#154). One row per (source, mentioned user); read-state lives
here so a mention-only inbox needs no separate Notification model.

Revision ID: 0030
Revises: 0029
"""

from alembic import op
import sqlalchemy as sa


revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mentions",
        sa.Column("id", sa.UUID(), nullable=False),
        # What the mention lives in: issue_comment | doc_comment | issue_body | spec_body
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.UUID(), nullable=False),
        # Denormalized scoping (fast inbox/tenant filters without deep joins).
        sa.Column("repository_id", sa.UUID(), nullable=True),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        # Who was mentioned, and who mentioned them.
        sa.Column("mentioned_user_id", sa.UUID(), nullable=False),
        sa.Column("author_id", sa.UUID(), nullable=True),
        # Inbox read-state.
        sa.Column("is_read", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_mentions_repository_id_repositories"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["mentioned_user_id"], ["users.id"],
                                name=op.f("fk_mentions_mentioned_user_id_users"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"],
                                name=op.f("fk_mentions_author_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mentions")),
        # Idempotent per (source, recipient): re-parsing the same text is a no-op.
        sa.UniqueConstraint("source_type", "source_id", "mentioned_user_id",
                            name="uq_mention_source_user"),
    )
    op.create_index(op.f("ix_mentions_id"), "mentions", ["id"])
    op.create_index(op.f("ix_mentions_source"), "mentions", ["source_type", "source_id"])
    # Inbox: a user's mentions, filter by unread, order by recency.
    op.create_index("ix_mentions_recipient_read", "mentions", ["mentioned_user_id", "is_read"])
    op.create_index("ix_mentions_recipient_created", "mentions", ["mentioned_user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_mentions_recipient_created", table_name="mentions")
    op.drop_index("ix_mentions_recipient_read", table_name="mentions")
    op.drop_index(op.f("ix_mentions_source"), table_name="mentions")
    op.drop_index(op.f("ix_mentions_id"), table_name="mentions")
    op.drop_table("mentions")
