"""Triage pipeline output (ticket_analysis) + customer tier.

Revision ID: 0010
Revises: 0009
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("support_customers", sa.Column("tier", sa.String(length=16), nullable=True))

    op.create_table(
        "ticket_analysis",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("ticket_id", sa.UUID(), nullable=False),
        sa.Column("intent_summary", sa.Text(), nullable=True),
        sa.Column("category", sa.String(length=32), nullable=True),
        sa.Column("entities", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("sentiment", sa.String(length=16), nullable=True),
        sa.Column("severity", sa.String(length=16), nullable=True),
        sa.Column("affected_functionality", sa.Text(), nullable=True),
        sa.Column("blast_radius", sa.String(length=16), nullable=True),
        sa.Column("understand_confidence", sa.Float(), nullable=True),
        sa.Column("known_issue_ticket_id", sa.UUID(), nullable=True),
        sa.Column("known_issue_confidence", sa.Float(), nullable=True),
        sa.Column("kb_citations", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("customer_tier", sa.String(length=16), nullable=True),
        sa.Column("priority", sa.String(length=4), nullable=True),
        sa.Column("routing_destination", sa.String(length=32), nullable=True),
        sa.Column("routing_reason", sa.Text(), nullable=True),
        sa.Column("model", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["ticket_id"], ["support_tickets.id"],
                                name=op.f("fk_ticket_analysis_ticket_id_support_tickets"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["known_issue_ticket_id"], ["support_tickets.id"],
                                name=op.f("fk_ticket_analysis_known_issue_ticket_id_support_tickets"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ticket_analysis")),
        sa.UniqueConstraint("ticket_id", name="uq_ticket_analysis_ticket"),
    )
    op.create_index(op.f("ix_ticket_analysis_id"), "ticket_analysis", ["id"])
    op.create_index(op.f("ix_ticket_analysis_ticket_id"), "ticket_analysis", ["ticket_id"], unique=True)


def downgrade() -> None:
    op.drop_table("ticket_analysis")
    op.drop_column("support_customers", "tier")
