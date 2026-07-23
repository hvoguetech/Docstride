"""Add target_secrets_enc to lovable_migrations (Provision target credentials).

Encrypted JSON blob of the target-side tokens (Vercel, Supabase Management) the Provision stage
uses to create the target projects. Column added to our own alembic-managed table (created in
0053) — a normal ALTER, prod-safe.

Revision ID: 0054
Revises: 0053
"""

from alembic import op
import sqlalchemy as sa


revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("lovable_migrations", sa.Column("target_secrets_enc", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("lovable_migrations", "target_secrets_enc")
