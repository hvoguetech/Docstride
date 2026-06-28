"""Workspace Slack install (OAuth "Add to Slack"): per-workspace bot token + team.

Revision ID: 0013
Revises: 0012
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_slack_installs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("team_id", sa.String(length=32), nullable=False),
        sa.Column("team_name", sa.String(length=255), nullable=True),
        sa.Column("bot_user_id", sa.String(length=32), nullable=True),
        sa.Column("bot_token_enc", sa.Text(), nullable=False),
        sa.Column("authed_user_id", sa.String(length=32), nullable=True),
        sa.Column("scope", sa.Text(), nullable=True),
        sa.Column("installed_by_id", sa.UUID(), nullable=True),
        sa.Column("raw", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_workspace_slack_installs_workspace_id_workspaces"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["installed_by_id"], ["users.id"],
                                name=op.f("fk_workspace_slack_installs_installed_by_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_slack_installs")),
        sa.UniqueConstraint("workspace_id", name="uq_workspace_slack_installs_workspace"),
        sa.UniqueConstraint("team_id", name="uq_workspace_slack_installs_team"),
    )
    op.create_index(op.f("ix_workspace_slack_installs_id"), "workspace_slack_installs", ["id"])
    op.create_index(op.f("ix_workspace_slack_installs_workspace_id"), "workspace_slack_installs", ["workspace_id"])
    op.create_index(op.f("ix_workspace_slack_installs_team_id"), "workspace_slack_installs", ["team_id"])


def downgrade() -> None:
    op.drop_table("workspace_slack_installs")
