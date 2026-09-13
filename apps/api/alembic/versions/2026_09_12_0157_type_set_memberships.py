"""Per-workspace type-set membership + starred default (atlas — Types redesign).

Revision ID: 0157
Revises: 0156
"""

from alembic import op
import sqlalchemy as sa


revision = "0157"
down_revision = "0156"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "type_set_memberships",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("workflow_slug", sa.String(length=64), nullable=False),
        sa.Column("category_slug", sa.String(length=80), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_type_set_memberships_workspace_id_workspaces"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"],
                                name=op.f("fk_type_set_memberships_created_by_id_users"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_type_set_memberships")),
        sa.UniqueConstraint("workspace_id", "workflow_slug", "category_slug",
                            name="uq_type_set_membership"),
    )
    op.create_index(op.f("ix_type_set_memberships_id"), "type_set_memberships", ["id"])
    op.create_index(op.f("ix_type_set_memberships_workspace_id"), "type_set_memberships", ["workspace_id"])
    op.create_index(op.f("ix_type_set_memberships_workflow_slug"), "type_set_memberships", ["workflow_slug"])


def downgrade() -> None:
    op.drop_table("type_set_memberships")
