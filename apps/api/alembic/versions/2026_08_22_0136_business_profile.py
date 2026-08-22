"""business_profile — workspace business/company context + per-product override (atlas #656).

{website, summary} that grounds product onboarding. Set on the workspace as the default; a product may
override it. Additive + idempotent.

Revision ID: 0136
Revises: 0135
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0136"
down_revision = "0135"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    ws_cols = {c["name"] for c in insp.get_columns("workspaces")}
    if "business_profile" not in ws_cols:
        op.add_column("workspaces", sa.Column("business_profile", postgresql.JSONB(), nullable=True))
    p_cols = {c["name"] for c in insp.get_columns("products")}
    if "business_profile" not in p_cols:
        op.add_column("products", sa.Column("business_profile", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("products", "business_profile")
    op.drop_column("workspaces", "business_profile")
