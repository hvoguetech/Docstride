"""Document lifecycle: version labels, custom stages, GitHub mirror.

* version_labels / document_version_labels — workspace label set; (document, label) unique so a label
  points at exactly one revision.
* document_stages + documents.stage_key — workspace-defined stages, each mapped to a built-in phase.
* github_doc_mirrors + document_revisions.git_* — one-way mirror of published docs to GitHub, with the
  commit SHA recorded per revision.

Additive + idempotent.

Revision ID: 0160
Revises: 0159
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "0160"
down_revision = "0159"
branch_labels = None
depends_on = None


def _has_table(t: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(t)


def _has_column(t: str, c: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return insp.has_table(t) and any(col["name"] == c for col in insp.get_columns(t))


def upgrade() -> None:
    if not _has_table("version_labels"):
        op.create_table(
            "version_labels",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("key", sa.String(40), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("color", sa.String(16), nullable=False, server_default="#64748B"),
            sa.Column("protected", sa.Boolean, nullable=False, server_default=sa.text("false")),
            sa.Column("position", sa.Integer, nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("workspace_id", "key", name="uq_version_label_ws_key"),
        )
    if not _has_table("document_version_labels"):
        op.create_table(
            "document_version_labels",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("document_id", UUID(as_uuid=True), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("label_id", UUID(as_uuid=True), sa.ForeignKey("version_labels.id", ondelete="CASCADE"), nullable=False),
            sa.Column("revision_id", UUID(as_uuid=True), sa.ForeignKey("document_revisions.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("set_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("set_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("document_id", "label_id", name="uq_doc_version_label"),
        )
    if not _has_table("document_stages"):
        op.create_table(
            "document_stages",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("key", sa.String(40), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("color", sa.String(16), nullable=False, server_default="#94A3B8"),
            sa.Column("phase", sa.String(20), nullable=False),
            sa.Column("position", sa.Integer, nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("workspace_id", "key", name="uq_document_stage_ws_key"),
        )
    if not _has_column("documents", "stage_key"):
        op.add_column("documents", sa.Column("stage_key", sa.String(40), nullable=True))
    if not _has_table("github_doc_mirrors"):
        op.create_table(
            "github_doc_mirrors",
            sa.Column("workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("repo_full_name", sa.String(200), nullable=False),
            sa.Column("branch", sa.String(200), nullable=False, server_default="main"),
            sa.Column("base_path", sa.String(300), nullable=False, server_default="docs/atlas"),
            sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
    for col, typ in (("git_commit_sha", sa.String(40)), ("git_path", sa.String(500)),
                     ("git_synced_at", sa.DateTime(timezone=True)), ("git_sync_error", sa.Text)):
        if not _has_column("document_revisions", col):
            op.add_column("document_revisions", sa.Column(col, typ, nullable=True))


def downgrade() -> None:
    for col in ("git_sync_error", "git_synced_at", "git_path", "git_commit_sha"):
        if _has_column("document_revisions", col):
            op.drop_column("document_revisions", col)
    op.execute("DROP TABLE IF EXISTS github_doc_mirrors")
    if _has_column("documents", "stage_key"):
        op.drop_column("documents", "stage_key")
    op.execute("DROP TABLE IF EXISTS document_stages")
    op.execute("DROP TABLE IF EXISTS document_version_labels")
    op.execute("DROP TABLE IF EXISTS version_labels")
