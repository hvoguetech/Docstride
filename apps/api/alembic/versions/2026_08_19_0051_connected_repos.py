"""Connected repositories — attach-existing-repo builder state (atlas #303, epic #302).

New ``connected_repos`` table: the GitHub App installation + repo identity, the detected run recipe
(#304) + confidence, the scan/index lifecycle, and the warm VM reused across iterations (#308).
Additive — a new table only; touches nothing the spec workflow reads/writes.

Revision ID: 0051
Revises: 0050
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "connected_repos",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("repository_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True),
        sa.Column("installation_id", sa.BigInteger(), nullable=True),
        sa.Column("github_full_name", sa.String(length=255), nullable=True),
        sa.Column("default_branch", sa.String(length=255), nullable=True),
        sa.Column("run_recipe", postgresql.JSONB(), nullable=True),
        sa.Column("recipe_confidence", sa.Float(), nullable=True),
        sa.Column("scan_status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("index_status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("active_vm_id", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("repository_id", name="uq_connected_repos_repository"),
    )
    op.create_index("ix_connected_repos_repository_id", "connected_repos", ["repository_id"])
    op.create_index("ix_connected_repos_installation_id", "connected_repos", ["installation_id"])


def downgrade() -> None:
    op.drop_index("ix_connected_repos_installation_id", table_name="connected_repos")
    op.drop_index("ix_connected_repos_repository_id", table_name="connected_repos")
    op.drop_table("connected_repos")
