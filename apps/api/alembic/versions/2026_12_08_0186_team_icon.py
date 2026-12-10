"""Team icon and colour.

Adds ``teams.icon`` (an icon key, e.g. "rocket") and ``teams.color`` (a palette key, e.g. "pink"),
shown on the Members & teams page. Both optional; existing teams show coloured initials.

Revision ID: 0186
Revises: 0185
"""

from alembic import op
import sqlalchemy as sa


revision = "0186"
down_revision = "0185"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("teams", sa.Column("icon", sa.String(32), nullable=True))
    op.add_column("teams", sa.Column("color", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("teams", "color")
    op.drop_column("teams", "icon")
