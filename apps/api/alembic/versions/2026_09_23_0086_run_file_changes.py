"""Engineering Memory P2 — run_file_changes: authoritative files/components touched (atlas #521).

Additive: one row per (run, file) an agent run edited/wrote, derived deterministically from the
trace, tagged with a repo-relative path + component_key + is_test, linked to the run and (when
written) the Engineering Memory Record. Powers authoritative Files Changed / Regression Tests /
Related Components and the "what do we know about component X?" aggregation.

Revision ID: 0086
Revises: 0085
"""

from alembic import op
import sqlalchemy as sa


revision = "0086"
down_revision = "0085"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "run_file_changes",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("record_document_id", sa.UUID(), nullable=True),
        sa.Column("repository_id", sa.UUID(), nullable=True),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("file_path", sa.String(length=1024), nullable=False),
        sa.Column("component_key", sa.String(length=512), nullable=False),
        sa.Column("change_kind", sa.String(length=16), server_default="edit", nullable=False),
        sa.Column("is_test", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["agent_runs.id"], name=op.f("fk_run_file_changes_run_id_agent_runs"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["record_document_id"], ["documents.id"], name=op.f("fk_run_file_changes_record_document_id_documents"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], name=op.f("fk_run_file_changes_repository_id_repositories"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name=op.f("fk_run_file_changes_workspace_id_workspaces"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_file_changes")),
        sa.UniqueConstraint("run_id", "file_path", name="uq_run_file_changes_run_file"),
    )
    op.create_index(op.f("ix_run_file_changes_id"), "run_file_changes", ["id"])
    op.create_index(op.f("ix_run_file_changes_run_id"), "run_file_changes", ["run_id"])
    op.create_index(op.f("ix_run_file_changes_record_document_id"), "run_file_changes", ["record_document_id"])
    op.create_index(op.f("ix_run_file_changes_repository_id"), "run_file_changes", ["repository_id"])
    op.create_index("ix_run_file_changes_repo_component", "run_file_changes", ["repository_id", "component_key"])


def downgrade() -> None:
    op.drop_index("ix_run_file_changes_repo_component", table_name="run_file_changes")
    op.drop_index(op.f("ix_run_file_changes_repository_id"), table_name="run_file_changes")
    op.drop_index(op.f("ix_run_file_changes_record_document_id"), table_name="run_file_changes")
    op.drop_index(op.f("ix_run_file_changes_run_id"), table_name="run_file_changes")
    op.drop_index(op.f("ix_run_file_changes_id"), table_name="run_file_changes")
    op.drop_table("run_file_changes")
