"""GitHub OAuth connection (workspace_github_oauth) — the "Connect with GitHub" path.

Revision ID: 0018
Revises: 0017
"""

from alembic import op
import sqlalchemy as sa


revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_github_oauth",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("github_login", sa.String(length=255), nullable=True),
        sa.Column("github_user_id", sa.BigInteger(), nullable=True),
        sa.Column("access_token_enc", sa.Text(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=True),
        sa.Column("connected_by_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_workspace_github_oauth_workspace_id_workspaces"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["connected_by_id"], ["users.id"],
                                name=op.f("fk_workspace_github_oauth_connected_by_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_github_oauth")),
        sa.UniqueConstraint("workspace_id", name="uq_workspace_github_oauth_workspace"),
    )
    op.create_index(op.f("ix_workspace_github_oauth_id"), "workspace_github_oauth", ["id"])
    op.create_index(op.f("ix_workspace_github_oauth_workspace_id"), "workspace_github_oauth", ["workspace_id"])


def downgrade() -> None:
    op.drop_table("workspace_github_oauth")
