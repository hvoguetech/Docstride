"""Unified governance: the ``decisions`` table.

One row per point where an agent surfaced options / a proposal / a question and a human's choice
was (or should be) recorded — the substrate for the unified Governance surface and forward-only
decision capture. Idempotent create: no-op where the table already exists (fresh/CI DBs), a real
create on the adopted prod DB. Additive only.

Revision ID: 0098
Revises: 0097
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0098"
down_revision = "0097"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("decisions"):
        return
    op.create_table(
        "decisions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=True),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("source_ref", sa.String(length=255), nullable=True),
        sa.Column("header", sa.String(length=255), nullable=True),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("multi_select", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("chosen", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("decided_by", sa.UUID(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_decisions_repository_id_repositories"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_decisions_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"],
                                name=op.f("fk_decisions_run_id_agent_runs"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["decided_by"], ["users.id"],
                                name=op.f("fk_decisions_decided_by_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decisions")),
        sa.UniqueConstraint("source", "source_ref", name="uq_decisions_source_ref"),
    )
    op.create_index(op.f("ix_decisions_id"), "decisions", ["id"])
    op.create_index(op.f("ix_decisions_repository_id"), "decisions", ["repository_id"])
    op.create_index(op.f("ix_decisions_workspace_id"), "decisions", ["workspace_id"])
    op.create_index(op.f("ix_decisions_run_id"), "decisions", ["run_id"])
    op.create_index(op.f("ix_decisions_source"), "decisions", ["source"])
    op.create_index(op.f("ix_decisions_source_ref"), "decisions", ["source_ref"])
    op.create_index(op.f("ix_decisions_status"), "decisions", ["status"])
    op.create_index("ix_decisions_repo_status", "decisions", ["repository_id", "status"])
    op.create_index("ix_decisions_run", "decisions", ["run_id"])


def downgrade() -> None:
    if _has_table("decisions"):
        op.drop_table("decisions")
