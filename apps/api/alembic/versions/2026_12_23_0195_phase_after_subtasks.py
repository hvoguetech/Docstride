"""Phases that wait for subtasks.

Adds ``phase_templates.after_subtasks`` (boolean, default false). A phase marked this way can't be
handed to while the issue has open subtasks, e.g. a code review that should only start once every
workstream subtask is done.

Revision ID: 0195
Revises: 0194
"""

from alembic import op
import sqlalchemy as sa


revision = "0195"
down_revision = "0194"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("phase_templates", sa.Column("after_subtasks", sa.Boolean(), nullable=False,
                                               server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("phase_templates", "after_subtasks")
