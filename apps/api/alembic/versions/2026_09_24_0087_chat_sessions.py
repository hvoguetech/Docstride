"""chat_sessions — first-class workspace-scoped conversations, unify doc threads (atlas #527).

Adds chat_sessions; adds session_messages.session_id and makes session_messages.document_id
nullable; then backfills: one ChatSession per document that already has a conversation, with
its messages linked. Additive + idempotent (safe to re-run); non-destructive (existing rows
keep document_id).

Revision ID: 0087
Revises: 0086
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0087"
down_revision = "0086"
branch_labels = None
depends_on = None


def _insp():
    return sa.inspect(op.get_bind())


def _has_table(table: str) -> bool:
    return table in _insp().get_table_names()


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in _insp().get_columns(table))


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")  # gen_random_uuid() for the backfill

    if not _has_table("chat_sessions"):
        op.create_table(
            "chat_sessions",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True),
            sa.Column("repository_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("repositories.id", ondelete="SET NULL"), nullable=True),
            sa.Column("document_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
            sa.Column("title", sa.String(length=200), nullable=True),
            sa.Column("created_by_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        )
        op.create_index("ix_chat_sessions_workspace_id", "chat_sessions", ["workspace_id"])
        op.create_index("ix_chat_sessions_repository_id", "chat_sessions", ["repository_id"])
        op.create_index("ix_chat_sessions_document_id", "chat_sessions", ["document_id"])
        op.create_index("ix_chat_sessions_workspace_updated", "chat_sessions", ["workspace_id", "updated_at"])

    if not _has_column("session_messages", "session_id"):
        op.add_column("session_messages",
                      sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=True))
        op.create_foreign_key(
            "fk_session_messages_session_id", "session_messages", "chat_sessions",
            ["session_id"], ["id"], ondelete="CASCADE",
        )
        op.create_index("ix_session_messages_session_id", "session_messages", ["session_id"])
        op.create_index("ix_session_messages_session_created", "session_messages",
                        ["session_id", "created_at"])

    # session_messages.document_id: NOT NULL → nullable (a session can be a general chat).
    op.alter_column("session_messages", "document_id", existing_type=postgresql.UUID(as_uuid=True),
                    nullable=True)

    # ── Backfill: one ChatSession per document that has a conversation, then link its messages.
    # NOT EXISTS guard makes the insert idempotent; workspace falls back to the repo's workspace.
    op.execute(
        """
        INSERT INTO chat_sessions (id, workspace_id, repository_id, document_id, title,
                                   created_by_id, created_at, updated_at)
        SELECT gen_random_uuid(),
               COALESCE(d.workspace_id, r.workspace_id),
               d.repository_id,
               d.id,
               LEFT(COALESCE(d.title, 'Untitled'), 200),
               d.author_id,
               now(), now()
        FROM documents d
        LEFT JOIN repositories r ON r.id = d.repository_id
        WHERE d.id IN (SELECT DISTINCT document_id FROM session_messages WHERE document_id IS NOT NULL)
          AND NOT EXISTS (SELECT 1 FROM chat_sessions cs WHERE cs.document_id = d.id)
        """
    )
    op.execute(
        """
        UPDATE session_messages sm
        SET session_id = cs.id
        FROM chat_sessions cs
        WHERE cs.document_id = sm.document_id
          AND sm.session_id IS NULL
          AND sm.document_id IS NOT NULL
        """
    )


def downgrade() -> None:
    if _has_column("session_messages", "session_id"):
        for ix in ("ix_session_messages_session_created", "ix_session_messages_session_id"):
            try:
                op.drop_index(ix, table_name="session_messages")
            except Exception:
                pass
        op.drop_constraint("fk_session_messages_session_id", "session_messages", type_="foreignkey")
        op.drop_column("session_messages", "session_id")
    if _has_table("chat_sessions"):
        op.drop_table("chat_sessions")
    # Leave session_messages.document_id nullable — re-adding NOT NULL could fail on general chats.
