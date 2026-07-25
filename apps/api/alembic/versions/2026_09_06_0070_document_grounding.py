"""Document grounding — what project context the writer grounded on (atlas #401).

Adds ``grounding`` (JSONB ``{specs, code, issues}``) to ``documents`` — the counts the spec writer
used to ground the last generation, powering the "Grounded on N specs · M code · K issues" chip.
Additive nullable column.

Revision ID: 0070
Revises: 0069
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("grounding", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "grounding")
