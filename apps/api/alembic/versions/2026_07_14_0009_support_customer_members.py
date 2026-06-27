"""Two-audience scoping: workspace-scope client accounts + link client login users.

A user in support_customer_members is a CLIENT (portal-scoped to their account's
tickets); a user with none is STAFF (centralized console). FR (client portal).

Revision ID: 0009
Revises: 0008
"""

from alembic import op
import sqlalchemy as sa


revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("support_customers", sa.Column("workspace_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_support_customers_workspace_id_workspaces"),
        "support_customers", "workspaces", ["workspace_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index(op.f("ix_support_customers_workspace_id"), "support_customers", ["workspace_id"])

    op.create_table(
        "support_customer_members",
        sa.Column("customer_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["support_customers.id"],
                                name=op.f("fk_support_customer_members_customer_id_support_customers"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"],
                                name=op.f("fk_support_customer_members_user_id_users"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("customer_id", "user_id", name=op.f("pk_support_customer_members")),
    )
    op.create_index(op.f("ix_support_customer_members_user_id"), "support_customer_members", ["user_id"])


def downgrade() -> None:
    op.drop_table("support_customer_members")
    op.drop_index(op.f("ix_support_customers_workspace_id"), table_name="support_customers")
    op.drop_constraint(op.f("fk_support_customers_workspace_id_workspaces"),
                       "support_customers", type_="foreignkey")
    op.drop_column("support_customers", "workspace_id")
