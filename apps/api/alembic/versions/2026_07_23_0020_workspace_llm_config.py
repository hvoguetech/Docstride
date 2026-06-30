"""Per-workspace LLM credentials (workspace_llm_config) — BYO Anthropic key.

Revision ID: 0020
Revises: 0019
"""

from alembic import op
import sqlalchemy as sa


revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_llm_config",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("anthropic_api_key_enc", sa.Text(), nullable=True),
        sa.Column("anthropic_model", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_workspace_llm_config_workspace_id_workspaces"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_llm_config")),
        sa.UniqueConstraint("workspace_id", name="uq_workspace_llm_config_workspace"),
    )
    op.create_index(op.f("ix_workspace_llm_config_id"), "workspace_llm_config", ["id"])
    op.create_index(op.f("ix_workspace_llm_config_workspace_id"), "workspace_llm_config", ["workspace_id"])


def downgrade() -> None:
    op.drop_table("workspace_llm_config")
