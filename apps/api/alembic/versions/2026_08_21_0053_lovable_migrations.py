"""Lovable → Vercel + own Supabase migration records — lovable_migrations table.

A first-class, resumable record of one Lovable app migration (spec v3, doc 06e914ee). New,
standalone table — prod-safe on the Alembic-adopted DB (it doesn't exist yet, so `upgrade head`
creates it; no column added to an existing table).

Revision ID: 0053
Revises: 0052
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lovable_migrations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("repository_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_repo", sa.String(length=512), nullable=False),
        sa.Column("source_ref", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="created", nullable=False),
        sa.Column("current_stage", sa.String(length=20), server_default="connect", nullable=False),
        sa.Column("phase", sa.String(length=20), server_default="pre_cutover", nullable=False),
        sa.Column("detected", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("target", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("stages", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_lovable_migrations_id", "lovable_migrations", ["id"])
    op.create_index("ix_lovable_migrations_repository_id", "lovable_migrations", ["repository_id"])
    op.create_index("ix_lovable_migrations_workspace_id", "lovable_migrations", ["workspace_id"])
    op.create_index("ix_lovable_migrations_created_by_id", "lovable_migrations", ["created_by_id"])
    op.create_index("ix_lovable_migrations_status", "lovable_migrations", ["status"])
    op.create_index("ix_lovable_migrations_repo_status", "lovable_migrations", ["repository_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_lovable_migrations_repo_status", table_name="lovable_migrations")
    op.drop_index("ix_lovable_migrations_status", table_name="lovable_migrations")
    op.drop_index("ix_lovable_migrations_created_by_id", table_name="lovable_migrations")
    op.drop_index("ix_lovable_migrations_workspace_id", table_name="lovable_migrations")
    op.drop_index("ix_lovable_migrations_repository_id", table_name="lovable_migrations")
    op.drop_index("ix_lovable_migrations_id", table_name="lovable_migrations")
    op.drop_table("lovable_migrations")
