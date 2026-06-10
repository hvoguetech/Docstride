"""Add agent webhook columns to workspaces table

Revision ID: 004
Revises: 003
Create Date: 2026-06-09 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("workspaces", sa.Column("agent_webhook_url", sa.String(500), nullable=True))
    op.add_column("workspaces", sa.Column("agent_webhook_secret", sa.String(200), nullable=True))


def downgrade() -> None:
    op.drop_column("workspaces", "agent_webhook_secret")
    op.drop_column("workspaces", "agent_webhook_url")
