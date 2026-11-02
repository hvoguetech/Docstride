"""Versioned issue files and "built from" provenance (docs/agent-work-journal-plan.md, part I).

* attachments: asset_id (the logical file; v1's own id), version, supersedes_id, status
  (current | superseded | deprecated), note, sha256, deprecated_reason, status_changed_by_id,
  status_changed_at — existing rows become v1, current
* issue_file_reads (new) — every time an agent reads an issue file (API, MCP or download)
* work_inputs (new) — one "built from" snapshot per output (PR, commit, dev-done hand-off)
* issue_file_looks (new) — when each user last listed an issue's files ("changed since last look");
  kept apart from issue_views so listing files never moves the feedback / page-view cursor

Additive; existing rows are unaffected.

Revision ID: 0166
Revises: 0165
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "0166"
down_revision = "0165"
branch_labels = None
depends_on = None


def _has_table(t: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(t)


def _has_column(t: str, c: str) -> bool:
    return any(col["name"] == c for col in sa.inspect(op.get_bind()).get_columns(t))


def upgrade() -> None:
    for col in (
        sa.Column("asset_id", UUID(as_uuid=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("supersedes_id", UUID(as_uuid=True), sa.ForeignKey("attachments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="current"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("deprecated_reason", sa.Text(), nullable=True),
        sa.Column("status_changed_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
    ):
        if not _has_column("attachments", col.name):
            op.add_column("attachments", col)
    op.execute("UPDATE attachments SET asset_id = id WHERE asset_id IS NULL")
    op.execute("CREATE INDEX IF NOT EXISTS ix_attachments_asset_id ON attachments (asset_id)")

    if not _has_table("issue_file_reads"):
        op.create_table(
            "issue_file_reads",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("issue_id", UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
            sa.Column("attachment_id", UUID(as_uuid=True), sa.ForeignKey("attachments.id", ondelete="CASCADE"), nullable=False),
            sa.Column("reader_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("run_id", UUID(as_uuid=True), nullable=True),
            sa.Column("via", sa.String(16), nullable=False, server_default="api"),
            sa.Column("read_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_issue_file_reads_issue_reader", "issue_file_reads", ["issue_id", "reader_id"])

    if not _has_table("work_inputs"):
        op.create_table(
            "work_inputs",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("issue_id", UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
            sa.Column("output_kind", sa.String(16), nullable=False),   # pr | commit | dev_done
            sa.Column("output_ref", sa.String(255), nullable=True),     # PR number / commit sha
            sa.Column("output_url", sa.Text(), nullable=True),
            sa.Column("run_id", UUID(as_uuid=True), nullable=True),
            sa.Column("created_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("files", JSONB(), nullable=False, server_default="[]"),
            sa.Column("specs", JSONB(), nullable=False, server_default="[]"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_work_inputs_issue_id", "work_inputs", ["issue_id"])

    if not _has_table("issue_file_looks"):
        op.create_table(
            "issue_file_looks",
            sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("issue_id", UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("issue_file_looks")
    op.drop_table("work_inputs")
    op.drop_table("issue_file_reads")
    op.execute("DROP INDEX IF EXISTS ix_attachments_asset_id")
    for c in ("status_changed_at", "status_changed_by_id", "deprecated_reason", "sha256", "note",
              "status", "supersedes_id", "version", "asset_id"):
        op.drop_column("attachments", c)
