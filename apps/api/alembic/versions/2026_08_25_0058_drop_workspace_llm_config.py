"""Drop workspace_llm_config — superseded by per-stage AI config (epic #356 / atlas #358).

The per-workspace/per-provider table is no longer read by any consumer — all AI stages
resolve through ai_stage_config / ai_stage_override via ai_stage_resolver. It was empty in
prod. Idempotent drop; downgrade recreates the original anthropic-only shape for reversibility.

Revision ID: 0058
Revises: 0057
"""

from alembic import op
import sqlalchemy as sa


revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("workspace_llm_config"):
        op.drop_table("workspace_llm_config")


def downgrade() -> None:
    if _has_table("workspace_llm_config"):
        return
    op.create_table(
        "workspace_llm_config",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("anthropic_api_key_enc", sa.Text(), nullable=True),
        sa.Column("anthropic_model", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_workspace_llm_config_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_llm_config")),
        sa.UniqueConstraint("workspace_id", name="uq_workspace_llm_config_workspace"),
    )
    op.create_index(op.f("ix_workspace_llm_config_id"), "workspace_llm_config", ["id"])
    op.create_index(op.f("ix_workspace_llm_config_workspace_id"), "workspace_llm_config", ["workspace_id"])
