"""external-tracker 2-way sync foundation — connection + link + mapping tables (atlas #413).

Adds the three tables backing the provider-agnostic sync engine (Linear first, then Jira):
``workspace_linear_connection`` (per-workspace OAuth grant), ``issue_sync_links`` (the
provider-discriminated atlas↔external mapping with the echo-suppression ``sync_hash``), and
``project_sync_mappings`` (repository↔external project binding + field maps). Additive and
idempotent.

Revision ID: 0067
Revises: 0066
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return name in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_table("workspace_linear_connection"):
        op.create_table(
            "workspace_linear_connection",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "workspace_id", postgresql.UUID(as_uuid=True),
                sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column("linear_org_id", sa.String(64), nullable=True),
            sa.Column("linear_org_name", sa.String(255), nullable=True),
            sa.Column("access_token_enc", sa.Text(), nullable=False),
            sa.Column("refresh_token_enc", sa.Text(), nullable=True),
            sa.Column("scope", sa.Text(), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "connected_by_id", postgresql.UUID(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("workspace_id", name="uq_workspace_linear_connection_workspace"),
        )
        op.create_index("ix_workspace_linear_connection_workspace_id",
                        "workspace_linear_connection", ["workspace_id"])

    if not _has_table("issue_sync_links"):
        op.create_table(
            "issue_sync_links",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "workspace_id", postgresql.UUID(as_uuid=True),
                sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column("provider", sa.String(16), nullable=False),
            sa.Column("entity_type", sa.String(16), nullable=False),
            sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("external_id", sa.String(255), nullable=False),
            sa.Column("external_key", sa.String(64), nullable=True),
            sa.Column("external_url", sa.Text(), nullable=True),
            sa.Column("sync_hash", sa.String(64), nullable=True),
            sa.Column("origin", sa.String(16), nullable=True),
            sa.Column("last_direction", sa.String(16), nullable=True),
            sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("provider", "entity_type", "entity_id",
                                name="uq_issue_sync_links_provider_entity"),
            sa.UniqueConstraint("provider", "entity_type", "external_id",
                                name="uq_issue_sync_links_provider_external"),
        )
        op.create_index("ix_issue_sync_links_workspace_id", "issue_sync_links", ["workspace_id"])
        op.create_index("ix_issue_sync_links_provider", "issue_sync_links", ["provider"])
        op.create_index("ix_issue_sync_links_entity_id", "issue_sync_links", ["entity_id"])
        op.create_index("ix_issue_sync_links_external_id", "issue_sync_links", ["external_id"])

    if not _has_table("project_sync_mappings"):
        op.create_table(
            "project_sync_mappings",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "workspace_id", postgresql.UUID(as_uuid=True),
                sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column(
                "repository_id", postgresql.UUID(as_uuid=True),
                sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False,
            ),
            sa.Column("provider", sa.String(16), nullable=False),
            sa.Column("external_project_id", sa.String(255), nullable=False),
            sa.Column("external_project_name", sa.String(255), nullable=True),
            sa.Column("status_map", postgresql.JSONB(), nullable=True),
            sa.Column("priority_map", postgresql.JSONB(), nullable=True),
            sa.Column("label_map", postgresql.JSONB(), nullable=True),
            sa.Column("direction", sa.String(16), nullable=False, server_default="both"),
            sa.Column("auto_close_policy", sa.String(16), nullable=False, server_default="human_gated"),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("repository_id", "provider",
                                name="uq_project_sync_mappings_repository_provider"),
        )
        op.create_index("ix_project_sync_mappings_workspace_id", "project_sync_mappings", ["workspace_id"])
        op.create_index("ix_project_sync_mappings_repository_id", "project_sync_mappings", ["repository_id"])


def downgrade() -> None:
    if _has_table("project_sync_mappings"):
        op.drop_table("project_sync_mappings")
    if _has_table("issue_sync_links"):
        op.drop_table("issue_sync_links")
    if _has_table("workspace_linear_connection"):
        op.drop_table("workspace_linear_connection")
