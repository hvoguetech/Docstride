"""SpecOps signal idempotency (atlas #610).

Adds ``change_events.external_ref`` — the source's stable id for a signal (a Slack ts, a Linear/Jira
issue key, a webhook delivery id). Lets automated ingestion (webhook retries, pollers) be idempotent:
re-delivering the same signal returns the existing change event instead of duplicating it. Additive.

Revision ID: 0116
Revises: 0115
"""

from alembic import op
import sqlalchemy as sa


revision = "0116"
down_revision = "0115"
branch_labels = None
depends_on = None


def _cols(table: str):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("change_events"):
        return
    if "external_ref" not in _cols("change_events"):
        op.add_column("change_events", sa.Column("external_ref", sa.String(255), nullable=True))
        op.create_index("ix_change_events_external_ref", "change_events", ["external_ref"])


def downgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("change_events"):
        return
    if "external_ref" in _cols("change_events"):
        op.drop_index("ix_change_events_external_ref", table_name="change_events")
        op.drop_column("change_events", "external_ref")
