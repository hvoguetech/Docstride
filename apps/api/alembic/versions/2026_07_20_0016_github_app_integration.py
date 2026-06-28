"""GitHub App integration: per-workspace config + install (tokenless).

Revision ID: 0016
Revises: 0015
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_github_config",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("app_id", sa.String(length=32), nullable=True),
        sa.Column("app_slug", sa.String(length=100), nullable=True),
        sa.Column("client_id", sa.String(length=64), nullable=True),
        sa.Column("client_secret_enc", sa.Text(), nullable=True),
        sa.Column("private_key_enc", sa.Text(), nullable=True),
        sa.Column("webhook_secret_enc", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_workspace_github_config_workspace_id_workspaces"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_github_config")),
        sa.UniqueConstraint("workspace_id", name="uq_workspace_github_config_workspace"),
    )
    op.create_index(op.f("ix_workspace_github_config_id"), "workspace_github_config", ["id"])
    op.create_index(op.f("ix_workspace_github_config_workspace_id"), "workspace_github_config", ["workspace_id"])

    op.create_table(
        "workspace_github_installs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("installation_id", sa.BigInteger(), nullable=False),
        sa.Column("account_login", sa.String(length=255), nullable=True),
        sa.Column("account_type", sa.String(length=32), nullable=True),
        sa.Column("account_id", sa.BigInteger(), nullable=True),
        sa.Column("target_type", sa.String(length=32), nullable=True),
        sa.Column("repository_selection", sa.String(length=16), nullable=True),
        sa.Column("installed_by_id", sa.UUID(), nullable=True),
        sa.Column("raw", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_workspace_github_installs_workspace_id_workspaces"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["installed_by_id"], ["users.id"],
                                name=op.f("fk_workspace_github_installs_installed_by_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_github_installs")),
        sa.UniqueConstraint("workspace_id", name="uq_workspace_github_installs_workspace"),
        sa.UniqueConstraint("installation_id", name="uq_workspace_github_installs_installation"),
    )
    op.create_index(op.f("ix_workspace_github_installs_id"), "workspace_github_installs", ["id"])
    op.create_index(op.f("ix_workspace_github_installs_workspace_id"), "workspace_github_installs", ["workspace_id"])
    op.create_index(op.f("ix_workspace_github_installs_installation_id"),
                    "workspace_github_installs", ["installation_id"])


def downgrade() -> None:
    op.drop_table("workspace_github_installs")
    op.drop_table("workspace_github_config")
