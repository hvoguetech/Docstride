"""Spec clarifying/open questions — spec_questions table.

Persists the questions the drafting + planning agents raise (spec_writer's "Open questions",
spec_planner's clarifying_questions) so a human can answer them and feed the answers back to
refine the spec (ask → answer → refine). Additive; nothing else changes.

Revision ID: 0046
Revises: 0045
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "spec_questions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="open", nullable=False),
        sa.Column("source", sa.String(length=20), server_default="manual", nullable=False),
        sa.Column("answered_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["answered_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_spec_questions_id", "spec_questions", ["id"])
    op.create_index("ix_spec_questions_document_id", "spec_questions", ["document_id"])


def downgrade() -> None:
    op.drop_index("ix_spec_questions_document_id", table_name="spec_questions")
    op.drop_index("ix_spec_questions_id", table_name="spec_questions")
    op.drop_table("spec_questions")
