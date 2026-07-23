"""Agent definitions — control-plane registry (bindings) for the spec-pipeline agents.

The thin bindings table behind the Agents control plane (spec 6162984c). Built-in agent
defaults live in code (``app/models/agent_definition.BUILTIN_AGENTS``); this table stores only
per-workspace overrides of a built-in and future custom agents. It composes prompt_registry +
skills + workspace_llm at read time — no duplication of prompt/skill/model content, so there is
no data seed here (built-ins come from code).

Revision ID: 0042
Revises: 0041
"""

from alembic import op
import sqlalchemy as sa


revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_definitions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("node_type", sa.String(length=40), nullable=False, server_default="custom"),
        sa.Column("prompt_key", sa.String(length=80), nullable=True),
        sa.Column("skill_slugs", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("tool_policy", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_builtin", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("runtime", sa.String(length=20), nullable=False, server_default="spec_agent"),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_agent_definitions_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"],
                                name=op.f("fk_agent_definitions_created_by_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_definitions")),
        sa.UniqueConstraint("workspace_id", "key", name="uq_agent_def_workspace_key"),
    )
    op.create_index(op.f("ix_agent_definitions_id"), "agent_definitions", ["id"])
    op.create_index(op.f("ix_agent_definitions_workspace_id"), "agent_definitions", ["workspace_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_agent_definitions_workspace_id"), table_name="agent_definitions")
    op.drop_index(op.f("ix_agent_definitions_id"), table_name="agent_definitions")
    op.drop_table("agent_definitions")
