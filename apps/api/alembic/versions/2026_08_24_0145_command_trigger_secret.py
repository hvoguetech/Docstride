"""command inbound trigger secret (signed-URL webhook)

Adds ``commands.trigger_secret_enc`` — the per-command secret backing a signed inbound trigger URL
(/hooks/commands/{id}?sig=<hmac>). Nullable: a command has no inbound trigger until one is minted.

Revision ID: 0145
Revises: 0144
Create Date: 2026-08-24
"""

from alembic import op
import sqlalchemy as sa


revision = "0145"
down_revision = "0144"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("commands", sa.Column("trigger_secret_enc", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("commands", "trigger_secret_enc")
