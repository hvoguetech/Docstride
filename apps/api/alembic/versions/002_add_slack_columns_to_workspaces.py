"""Add Slack integration columns to workspaces table

Revision ID: 002
Revises: 001
Create Date: 2026-05-28 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

# revision identifiers
revision = '002'
down_revision = '001'
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    """True if ``table.column`` exists. Lets add_column stay idempotent against a DB
    already provisioned from the SQLAlchemy models (the real source of truth — the
    alembic chain is out of sync with the models and is not maintained)."""
    return any(c["name"] == column for c in inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    """Add Slack notification columns to workspaces table (idempotent)."""
    if not _has_column('workspaces', 'slack_webhook_url'):
        op.add_column('workspaces',
            sa.Column('slack_webhook_url', sa.String(500), nullable=True)
        )
    if not _has_column('workspaces', 'slack_channel'):
        op.add_column('workspaces',
            sa.Column('slack_channel', sa.String(100), nullable=True)
        )
    if not _has_column('workspaces', 'notifications_enabled'):
        op.add_column('workspaces',
            sa.Column('notifications_enabled', sa.Boolean, nullable=False, server_default='true')
        )


def downgrade() -> None:
    """Remove Slack notification columns from workspaces table."""
    op.drop_column('workspaces', 'notifications_enabled')
    op.drop_column('workspaces', 'slack_channel')
    op.drop_column('workspaces', 'slack_webhook_url')
