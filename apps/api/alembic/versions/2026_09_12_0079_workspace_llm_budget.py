"""workspaces.llm_virtual_key_enc + llm_monthly_budget_usd — per-workspace LLM spend key + budget.

LiteLLM Proxy spend gateway (atlas #490 P3 / #493): each workspace gets its own proxy virtual key
(Fernet-encrypted) so spend is metered + budget-capped per workspace. Budget is a nullable monthly
USD cap (null = unlimited). Additive + idempotent.

Revision ID: 0079
Revises: 0078
"""

from alembic import op
import sqlalchemy as sa


revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("workspaces", "llm_virtual_key_enc"):
        op.add_column("workspaces", sa.Column("llm_virtual_key_enc", sa.Text(), nullable=True))
    if not _has_column("workspaces", "llm_monthly_budget_usd"):
        op.add_column("workspaces", sa.Column("llm_monthly_budget_usd", sa.Numeric(12, 2), nullable=True))


def downgrade() -> None:
    if _has_column("workspaces", "llm_monthly_budget_usd"):
        op.drop_column("workspaces", "llm_monthly_budget_usd")
    if _has_column("workspaces", "llm_virtual_key_enc"):
        op.drop_column("workspaces", "llm_virtual_key_enc")
