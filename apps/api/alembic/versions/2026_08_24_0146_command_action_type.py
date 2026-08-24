"""command action_type + prompt_template + show_in_builder (first-class custom commands)

Promotes a Command to a first-class custom command: ``action_type`` (webhook|prompt|queue) is the
action discriminator, ``prompt_template`` holds the AI prompt for action_type='prompt', and
``show_in_builder`` controls whether it appears in the Builder slash-menu. Existing rows are
backfilled from the legacy delivery_mode (push→webhook, pull→queue).

Revision ID: 0146
Revises: 0145
Create Date: 2026-08-24
"""

from alembic import op
import sqlalchemy as sa


revision = "0146"
down_revision = "0145"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("commands", sa.Column("action_type", sa.String(length=20), nullable=False,
                                        server_default="queue"))
    op.add_column("commands", sa.Column("prompt_template", sa.Text(), nullable=True))
    op.add_column("commands", sa.Column("show_in_builder", sa.Boolean(), nullable=False,
                                        server_default="true"))
    # Backfill from the legacy delivery_mode so existing commands keep their behavior.
    op.execute("UPDATE commands SET action_type = "
               "CASE WHEN delivery_mode = 'push' THEN 'webhook' ELSE 'queue' END")


def downgrade() -> None:
    op.drop_column("commands", "show_in_builder")
    op.drop_column("commands", "prompt_template")
    op.drop_column("commands", "action_type")
