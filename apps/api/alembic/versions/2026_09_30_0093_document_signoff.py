"""Routed sign-off (DMS governance approval workflow).

Adds documents.signoff_status / signed_off_at and the document_signoffs table (one row per
routed approver). Additive + idempotent.

Revision ID: 0093
Revises: 0092
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0093"
down_revision = "0092"
branch_labels = None
depends_on = None


def _insp():
    return sa.inspect(op.get_bind())


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in _insp().get_columns(table))


def _has_table(table: str) -> bool:
    return _insp().has_table(table)


def upgrade() -> None:
    if not _has_column("documents", "signoff_status"):
        op.add_column("documents", sa.Column("signoff_status", sa.String(length=20), nullable=True))
    if not _has_column("documents", "signed_off_at"):
        op.add_column("documents", sa.Column("signed_off_at", sa.DateTime(timezone=True), nullable=True))

    if not _has_table("document_signoffs"):
        op.create_table(
            "document_signoffs",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("document_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
            sa.Column("approver_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("requested_by_id", postgresql.UUID(as_uuid=True),
                      sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("document_id", "approver_id",
                                name="uq_document_signoffs_document_id_approver_id"),
        )
        op.create_index("ix_document_signoffs_id", "document_signoffs", ["id"])
        op.create_index("ix_document_signoffs_document_id", "document_signoffs", ["document_id"])
        op.create_index("ix_document_signoffs_approver_id", "document_signoffs", ["approver_id"])


def downgrade() -> None:
    if _has_table("document_signoffs"):
        op.drop_table("document_signoffs")
    for col in ("signed_off_at", "signoff_status"):
        if _has_column("documents", col):
            op.drop_column("documents", col)
