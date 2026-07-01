"""Tech Stack Profile — workspace-default + repo-override palette (tech_stack_profiles).

Revision ID: 0024
Revises: 0023
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tech_stack_profiles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("repository_id", sa.UUID(), nullable=True),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_tech_stack_profiles_workspace_id_workspaces"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_tech_stack_profiles_repository_id_repositories"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tech_stack_profiles")),
        sa.CheckConstraint("(workspace_id IS NOT NULL) <> (repository_id IS NOT NULL)",
                           name="ck_tech_stack_profiles_one_scope"),
        sa.UniqueConstraint("workspace_id", name="uq_tech_stack_profiles_workspace"),
        sa.UniqueConstraint("repository_id", name="uq_tech_stack_profiles_repository"),
    )
    op.create_index(op.f("ix_tech_stack_profiles_id"), "tech_stack_profiles", ["id"])
    op.create_index(op.f("ix_tech_stack_profiles_workspace_id"), "tech_stack_profiles", ["workspace_id"])
    op.create_index(op.f("ix_tech_stack_profiles_repository_id"), "tech_stack_profiles", ["repository_id"])


def downgrade() -> None:
    op.drop_table("tech_stack_profiles")
