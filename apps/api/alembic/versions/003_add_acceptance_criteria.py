"""Add acceptance_criteria table

Revision ID: 003
Revises: 002
Create Date: 2026-06-09 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID, ENUM

# revision identifiers, used by Alembic.
revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create enum types
    ac_category = ENUM("functional", "performance", "security", "ux", name="ac_category", create_type=False)
    ac_status = ENUM("not_met", "met", "waived", name="ac_status", create_type=False)
    ac_category.create(op.get_bind(), checkfirst=True)
    ac_status.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "acceptance_criteria",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("section_id", UUID(as_uuid=True), sa.ForeignKey("spec_sections.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", ac_category, nullable=False, server_default="functional"),
        sa.Column("status", ac_status, nullable=False, server_default="not_met"),
        sa.Column("verified_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("evidence", sa.Text(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("acceptance_criteria")
    sa.Enum(name="ac_category").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="ac_status").drop(op.get_bind(), checkfirst=True)
