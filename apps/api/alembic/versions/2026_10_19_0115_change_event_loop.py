"""SpecOps change loop (atlas #609): proposal + applied decision + reference-doc source.

Extends ``change_events`` so a change can carry an optional source/evidence document, a proposed
addendum, and the decision recorded when it's applied — closing change → proposal → decision → new
spec revision. Additive + idempotent.

Revision ID: 0115
Revises: 0114
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0115"
down_revision = "0114"
branch_labels = None
depends_on = None


def _cols(table: str):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("change_events"):
        return
    cols = _cols("change_events")
    if "source_document_id" not in cols:
        op.add_column("change_events", sa.Column(
            "source_document_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True))
    if "proposal" not in cols:
        op.add_column("change_events", sa.Column("proposal", postgresql.JSONB(), nullable=True))
    if "decision_id" not in cols:
        op.add_column("change_events", sa.Column(
            "decision_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("decisions.id", ondelete="SET NULL"), nullable=True))


def downgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("change_events"):
        return
    cols = _cols("change_events")
    for c in ("decision_id", "proposal", "source_document_id"):
        if c in cols:
            op.drop_column("change_events", c)
