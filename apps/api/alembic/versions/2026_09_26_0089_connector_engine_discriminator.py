"""Connector engine discriminator (atlas #538) — engine + native_ref on the mapping tables.

Additive: an ``engine`` column (default 'activepieces') so multiple connector engines can coexist,
plus ``native_ref`` on connections (backfilled from ce_connection_id). Enables a one-adapter engine
swap without renaming tables.

Revision ID: 0089
Revises: 0088
"""

from alembic import op
import sqlalchemy as sa


revision = "0089"
down_revision = "0088"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("connector_connections",
                  sa.Column("engine", sa.String(length=40), nullable=False, server_default="activepieces"))
    op.add_column("connector_connections", sa.Column("native_ref", sa.String(length=200), nullable=True))
    op.add_column("activepieces_projects",
                  sa.Column("engine", sa.String(length=40), nullable=False, server_default="activepieces"))
    # Backfill native_ref from the existing AP connection id.
    op.execute("UPDATE connector_connections SET native_ref = ce_connection_id WHERE native_ref IS NULL")


def downgrade() -> None:
    op.drop_column("activepieces_projects", "engine")
    op.drop_column("connector_connections", "native_ref")
    op.drop_column("connector_connections", "engine")
