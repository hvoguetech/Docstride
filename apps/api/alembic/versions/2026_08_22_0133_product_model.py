"""products.model — the validated Product Model overlay (Flow 1 onboard, atlas Product-centric
workflow). ``model`` = confirmed source of truth; ``model_draft`` = the latest agent draft awaiting
reflect-and-confirm. Additive + idempotent.

Revision ID: 0133
Revises: 0132
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0133"
down_revision = "0132"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("products"):
        cols = {c["name"] for c in insp.get_columns("products")}
        if "model" not in cols:
            op.add_column("products", sa.Column("model", postgresql.JSONB(), nullable=True))
        if "model_draft" not in cols:
            op.add_column("products", sa.Column("model_draft", postgresql.JSONB(), nullable=True))
        if "model_confirmed_at" not in cols:
            op.add_column("products", sa.Column(
                "model_confirmed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("products"):
        cols = {c["name"] for c in insp.get_columns("products")}
        for c in ("model_confirmed_at", "model_draft", "model"):
            if c in cols:
                op.drop_column("products", c)
