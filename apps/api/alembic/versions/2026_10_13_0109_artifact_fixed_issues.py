"""Artifact ↔ fixed-issues snapshot.

Records which issues a build artifact shipped as fixed, captured when the artifact is completed
(for a milestone build, the milestone's closed issues at that moment). Lets one APK cover many
issues while still answering 'which issues are in this build', and survives later issue changes.

Revision ID: 0109
Revises: 0108
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0109"
down_revision = "0108"
branch_labels = None
depends_on = None


def _has_table(table: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table)


def upgrade() -> None:
    if _has_table("artifact_fixed_issues"):
        return
    op.create_table(
        "artifact_fixed_issues",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("artifact_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("issue_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["artifact_id"], ["artifacts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["issue_id"], ["issues.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("artifact_id", "issue_id", name="uq_artifact_fixed_issue"),
    )
    op.create_index("ix_artifact_fixed_issues_artifact_id", "artifact_fixed_issues", ["artifact_id"])
    op.create_index("ix_artifact_fixed_issues_issue_id", "artifact_fixed_issues", ["issue_id"])


def downgrade() -> None:
    if _has_table("artifact_fixed_issues"):
        op.drop_table("artifact_fixed_issues")
