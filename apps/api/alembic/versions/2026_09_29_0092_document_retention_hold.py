"""Records management (DMS governance): document legal hold + retention.

Adds documents.legal_hold / legal_hold_reason / retention_until / retention_reason. Additive +
idempotent.

Revision ID: 0092
Revises: 0091
"""

from alembic import op
import sqlalchemy as sa


revision = "0092"
down_revision = "0091"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("documents", "legal_hold"):
        op.add_column("documents", sa.Column("legal_hold", sa.Boolean(), nullable=False, server_default="false"))
    if not _has_column("documents", "legal_hold_reason"):
        op.add_column("documents", sa.Column("legal_hold_reason", sa.Text(), nullable=True))
    if not _has_column("documents", "retention_until"):
        op.add_column("documents", sa.Column("retention_until", sa.DateTime(timezone=True), nullable=True))
    if not _has_column("documents", "retention_reason"):
        op.add_column("documents", sa.Column("retention_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    for col in ("retention_reason", "retention_until", "legal_hold_reason", "legal_hold"):
        if _has_column("documents", col):
            op.drop_column("documents", col)
