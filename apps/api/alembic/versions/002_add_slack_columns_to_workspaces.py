"""Add Slack integration columns to workspaces table

Revision ID: 002
Revises: 001
Create Date: 2026-05-28 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers
revision = '002'
down_revision = '001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add Slack notification columns to workspaces table."""
    op.add_column('workspaces',
        sa.Column('slack_webhook_url', sa.String(500), nullable=True)
    )
    op.add_column('workspaces',
        sa.Column('slack_channel', sa.String(100), nullable=True)
    )
    op.add_column('workspaces',
        sa.Column('notifications_enabled', sa.Boolean, nullable=False, server_default='true')
    )


def downgrade() -> None:
    """Remove Slack notification columns from workspaces table."""
    op.drop_column('workspaces', 'notifications_enabled')
    op.drop_column('workspaces', 'slack_channel')
    op.drop_column('workspaces', 'slack_webhook_url')
