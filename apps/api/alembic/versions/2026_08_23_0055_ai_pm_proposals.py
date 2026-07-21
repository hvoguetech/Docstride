"""AI-PM Phase 1: proposals — the governance wrapper (atlas #361).

A first-class row for anything the AI PM suggests (typed payload + rationale, pending until a human
decides). Idempotent create: no-op where the table already exists (fresh/CI DBs via a future
baseline), a real create on the adopted prod DB. Additive only.

Revision ID: 0055
Revises: 0054
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("proposals"):
        return
    op.create_table(
        "proposals",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=True),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("proposed_by", sa.UUID(), nullable=True),
        sa.Column("decided_by", sa.UUID(), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_proposals_repository_id_repositories"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_proposals_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["proposed_by"], ["users.id"],
                                name=op.f("fk_proposals_proposed_by_users"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["decided_by"], ["users.id"],
                                name=op.f("fk_proposals_decided_by_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proposals")),
    )
    op.create_index(op.f("ix_proposals_id"), "proposals", ["id"])
    op.create_index(op.f("ix_proposals_repository_id"), "proposals", ["repository_id"])
    op.create_index(op.f("ix_proposals_workspace_id"), "proposals", ["workspace_id"])
    op.create_index(op.f("ix_proposals_kind"), "proposals", ["kind"])
    op.create_index(op.f("ix_proposals_status"), "proposals", ["status"])
    op.create_index("ix_proposals_repo_status", "proposals", ["repository_id", "status"])
    op.create_index("ix_proposals_kind_status", "proposals", ["kind", "status"])


def downgrade() -> None:
    if _has_table("proposals"):
        op.drop_table("proposals")
