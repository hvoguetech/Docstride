"""glossary-grounded generation knobs on graph_quality_configs (atlas #687)

Adds the workspace/repo policy knobs that control how the authored glossary shapes document
generation: grounding mode, which definitions ground, binding strength, and alias injection.
All nullable → inherit from the system defaults.

Revision ID: 0151
Revises: 0150
Create Date: 2026-09-02
"""

from alembic import op
import sqlalchemy as sa


revision = "0151"
down_revision = "0150"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("graph_quality_configs", sa.Column("glossary_grounding", sa.String(length=20), nullable=True))
    op.add_column("graph_quality_configs", sa.Column("glossary_scope", sa.String(length=20), nullable=True))
    op.add_column("graph_quality_configs", sa.Column("glossary_binding", sa.String(length=10), nullable=True))
    op.add_column("graph_quality_configs", sa.Column("glossary_include_aliases", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("graph_quality_configs", "glossary_include_aliases")
    op.drop_column("graph_quality_configs", "glossary_binding")
    op.drop_column("graph_quality_configs", "glossary_scope")
    op.drop_column("graph_quality_configs", "glossary_grounding")
