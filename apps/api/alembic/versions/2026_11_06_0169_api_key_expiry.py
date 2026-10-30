"""API key expiry + last use (docs/agent-readiness-plan.md, M3.1).

users.api_key_expires_at — a key past this moment is refused (NULL = no expiry, as before);
users.api_key_last_used_at — when the key last authenticated a request (throttled writes).
Additive.

Revision ID: 0169
Revises: 0168
"""

from alembic import op
import sqlalchemy as sa


revision = "0169"
down_revision = "0168"
branch_labels = None
depends_on = None


def upgrade() -> None:
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("users")}
    if "api_key_expires_at" not in cols:
        op.add_column("users", sa.Column("api_key_expires_at", sa.DateTime(timezone=True), nullable=True))
    if "api_key_last_used_at" not in cols:
        op.add_column("users", sa.Column("api_key_last_used_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "api_key_last_used_at")
    op.drop_column("users", "api_key_expires_at")
