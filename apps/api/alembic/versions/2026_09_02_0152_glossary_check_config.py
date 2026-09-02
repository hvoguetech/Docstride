"""glossary auto-check + auto-propose knobs (atlas #688/#689)

After a doc is generated/refined: glossary_autocheck flags glossary conflicts (contradictions +
coined synonyms) as open questions; glossary_autopropose proposes definitions for novel terms.

Revision ID: 0152
Revises: 0151
Create Date: 2026-09-02
"""

from alembic import op
import sqlalchemy as sa


revision = "0152"
down_revision = "0151"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("graph_quality_configs", sa.Column("glossary_autocheck", sa.Boolean(), nullable=True))
    op.add_column("graph_quality_configs", sa.Column("glossary_autopropose", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("graph_quality_configs", "glossary_autopropose")
    op.drop_column("graph_quality_configs", "glossary_autocheck")
