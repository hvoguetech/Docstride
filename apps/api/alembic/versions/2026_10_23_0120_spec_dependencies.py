"""SpecOps dependency edges (atlas #619).

Adds ``spec_dependencies`` — typed edges between spec objects (AC/section/assumption): AC *rests_on*
an assumption, AC *depends_on* another AC. The substrate for "if we remove X, what's affected?" and
"which requirements rest on unvalidated assumptions?". Additive + idempotent.

Revision ID: 0120
Revises: 0119
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0120"
down_revision = "0119"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("spec_dependencies"):
        return
    op.create_table(
        "spec_dependencies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True, index=True),
        sa.Column("document_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("from_type", sa.String(16), nullable=False),
        sa.Column("from_id", sa.String(64), nullable=False, index=True),
        sa.Column("from_ref", sa.String(255), nullable=True),
        sa.Column("to_type", sa.String(16), nullable=False),
        sa.Column("to_id", sa.String(64), nullable=False, index=True),
        sa.Column("to_ref", sa.String(255), nullable=True),
        sa.Column("kind", sa.String(24), nullable=False, server_default="depends_on"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    if _has_table("spec_dependencies"):
        op.drop_table("spec_dependencies")
