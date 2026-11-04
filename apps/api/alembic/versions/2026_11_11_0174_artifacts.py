"""Artifacts with provenance (docs/agent-loop-plan.md, step 4).

Extends ``artifacts`` so a build or report is a first-class output of a round: which round and phase made
it, what it was built from (commit, PR, the inputs snapshot), who produced it, the run, a build number,
its lifecycle (ready / superseded / rejected), sha256, and a URL for things that aren't files (a preview
deployment). ``file_asset_id`` becomes nullable for those. ``artifact_reads`` logs who fetched a build
(like issue_file_reads), so "tested by" and "read by" are answerable.

Additive.

Revision ID: 0174
Revises: 0173
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID


revision = "0174"
down_revision = "0173"
branch_labels = None
depends_on = None

NEW = [
    ("round_id", lambda: sa.Column("round_id", UUID(as_uuid=True), sa.ForeignKey("issue_rounds.id", ondelete="SET NULL"), nullable=True)),
    ("phase_key", lambda: sa.Column("phase_key", sa.String(40), nullable=True)),
    ("built_from", lambda: sa.Column("built_from", JSONB(), nullable=True)),
    ("produced_by_id", lambda: sa.Column("produced_by_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)),
    ("run_id", lambda: sa.Column("run_id", UUID(as_uuid=True), nullable=True)),
    ("build_number", lambda: sa.Column("build_number", sa.Integer(), nullable=True)),
    ("status", lambda: sa.Column("status", sa.String(16), nullable=False, server_default="ready")),
    ("sha256", lambda: sa.Column("sha256", sa.String(64), nullable=True)),
    ("url", lambda: sa.Column("url", sa.Text(), nullable=True)),
]


def _has_table(t: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(t)


def _has_column(t: str, c: str) -> bool:
    return c in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(t)}


def upgrade() -> None:
    for name, col in NEW:
        if not _has_column("artifacts", name):
            op.add_column("artifacts", col())
    op.alter_column("artifacts", "file_asset_id", existing_type=UUID(as_uuid=True), nullable=True)
    if not _has_table("artifact_reads"):
        op.create_table(
            "artifact_reads",
            sa.Column("id", UUID(as_uuid=True), primary_key=True),
            sa.Column("artifact_id", UUID(as_uuid=True), sa.ForeignKey("artifacts.id", ondelete="CASCADE"), nullable=False),
            sa.Column("issue_id", UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=True),
            sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("read_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_artifact_reads_artifact_id", "artifact_reads", ["artifact_id"])


def downgrade() -> None:
    if _has_table("artifact_reads"):
        op.drop_index("ix_artifact_reads_artifact_id", table_name="artifact_reads")
        op.drop_table("artifact_reads")
    op.execute("DELETE FROM artifacts WHERE file_asset_id IS NULL")
    op.alter_column("artifacts", "file_asset_id", existing_type=UUID(as_uuid=True), nullable=False)
    for name, _col in reversed(NEW):
        if _has_column("artifacts", name):
            op.drop_column("artifacts", name)
