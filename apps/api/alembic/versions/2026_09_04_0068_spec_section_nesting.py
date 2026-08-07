"""Nested spec sections — parent_id + level for per-subsection acceptance criteria (atlas #410).

Additive + nullable: existing rows become top-level (parent_id NULL, level 2), so flat consumers
are unaffected.

Revision ID: 0068
Revises: 0066

NOTE (parallel branches): this branches from 0066 alongside the external-tracker-sync 0067 on the
`feature/linear-oauth` branch. When the two branches merge, alembic will show two heads (0067, 0068)
— resolve with `alembic merge 0067 0068` at merge time. Numbered 0068 (not 0067) to avoid a
revision-id collision with the sync migration.
"""

from alembic import op
import sqlalchemy as sa


revision = "0068"
down_revision = "0066"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("spec_sections", sa.Column("parent_id", sa.UUID(), nullable=True))
    op.add_column("spec_sections", sa.Column("level", sa.Integer(),
                                             server_default="2", nullable=False))
    op.create_index(op.f("ix_spec_sections_parent_id"), "spec_sections", ["parent_id"])
    op.create_foreign_key(
        op.f("fk_spec_sections_parent_id_spec_sections"),
        "spec_sections", "spec_sections", ["parent_id"], ["id"], ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_spec_sections_parent_id_spec_sections"),
                       "spec_sections", type_="foreignkey")
    op.drop_index(op.f("ix_spec_sections_parent_id"), "spec_sections")
    op.drop_column("spec_sections", "level")
    op.drop_column("spec_sections", "parent_id")
