"""Notes — lightweight personal notes captured from a conversation (atlas #169/#170).

Personal by default (author-only), optionally shared to the workspace, optionally linked to an
issue/doc/PR. Repo-scoped with a denormalized workspace_id. Distinct from Documents (governed);
notes never feed agent retrieval.

Revision ID: 0033
Revises: 0032

(Renumbered 0032 → 0033 to chain after 0032_agent_message_subtype, which landed on the
same 0031 parent concurrently — resolves the alembic double-head.)
"""

from alembic import op
import sqlalchemy as sa


revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notes",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("author_id", sa.UUID(), nullable=True),
        sa.Column("is_shared", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("title", sa.String(length=512), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("source", sa.String(length=32), nullable=True),
        sa.Column("issue_number", sa.Integer(), nullable=True),
        sa.Column("doc_id", sa.UUID(), nullable=True),
        sa.Column("pr_url", sa.String(length=1024), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_notes_repository_id_repositories"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"],
                                name=op.f("fk_notes_author_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_notes")),
    )
    op.create_index(op.f("ix_notes_id"), "notes", ["id"])
    op.create_index(op.f("ix_notes_repository_id"), "notes", ["repository_id"])
    op.create_index("ix_notes_repo_author", "notes", ["repository_id", "author_id"])
    op.create_index("ix_notes_repo_shared", "notes", ["repository_id", "is_shared"])
    op.create_index("ix_notes_repo_created", "notes", ["repository_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_notes_repo_created", table_name="notes")
    op.drop_index("ix_notes_repo_shared", table_name="notes")
    op.drop_index("ix_notes_repo_author", table_name="notes")
    op.drop_index(op.f("ix_notes_repository_id"), table_name="notes")
    op.drop_index(op.f("ix_notes_id"), table_name="notes")
    op.drop_table("notes")
