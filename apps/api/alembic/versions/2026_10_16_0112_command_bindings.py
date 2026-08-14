"""Command overrides: bind a built-in capability to an external command.

Adds ``command_bindings`` — a ``(workspace_id, repository_id?, capability) → command_id`` mapping so
running a built-in capability (e.g. /refine) dispatches to an external workflow instead of the in-app
prompt flow. A repo-scoped binding overrides a workspace-default one. Additive + idempotent.
(docs/command-overrides-increment-1.md)

Revision ID: 0112
Revises: 0111
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0112"
down_revision = "0111"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("command_bindings"):
        return
    op.create_table(
        "command_bindings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("repository_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True, index=True),
        sa.Column("capability", sa.String(60), nullable=False, index=True),
        sa.Column("command_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("commands.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default="true"),
        sa.Column("created_by_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    # One binding per (workspace, capability) at the workspace-default level (repository_id NULL),
    # and one per (workspace, repository, capability) at the repo level. Partial indexes because a
    # plain unique over a nullable column treats NULLs as distinct.
    op.create_index("uq_command_binding_ws_cap", "command_bindings",
                    ["workspace_id", "capability"], unique=True,
                    postgresql_where=sa.text("repository_id IS NULL"))
    op.create_index("uq_command_binding_ws_repo_cap", "command_bindings",
                    ["workspace_id", "repository_id", "capability"], unique=True,
                    postgresql_where=sa.text("repository_id IS NOT NULL"))


def downgrade() -> None:
    if _has_table("command_bindings"):
        op.drop_table("command_bindings")
