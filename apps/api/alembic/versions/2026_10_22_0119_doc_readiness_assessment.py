"""SpecOps readiness assessment cache (atlas #614).

Adds ``documents.readiness_assessment`` (JSONB) — the last LLM dimension assessment (business
requirements / user flows / edge cases / engineering questions / security / analytics, each a
0-100 signal + note) so the readiness panel shows it without re-running the model every view.
Objective signals (AC coverage, assumptions, open changes) are computed live. Additive + idempotent.

Revision ID: 0119
Revises: 0118
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0119"
down_revision = "0118"
branch_labels = None
depends_on = None


def _cols(table: str):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("documents"):
        return
    if "readiness_assessment" not in _cols("documents"):
        op.add_column("documents", sa.Column("readiness_assessment", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("documents"):
        return
    if "readiness_assessment" in _cols("documents"):
        op.drop_column("documents", "readiness_assessment")
