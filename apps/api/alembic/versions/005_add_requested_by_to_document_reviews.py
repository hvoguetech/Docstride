"""Add requested_by_id to document_reviews

Records which user requested a review (previously dropped on the floor —
request_review knew current_user but never persisted it).

Revision ID: 005
Revises: 004
Create Date: 2026-06-09 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects.postgresql import UUID

# revision identifiers, used by Alembic.
revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    """Idempotency guard — see note in 002. The models, not this chain, own the schema."""
    return any(c["name"] == column for c in inspect(op.get_bind()).get_columns(table))


def _has_index(table: str, name: str) -> bool:
    insp = inspect(op.get_bind())
    return any(i["name"] == name for i in insp.get_indexes(table))


def upgrade() -> None:
    if not _has_column("document_reviews", "requested_by_id"):
        op.add_column(
            "document_reviews",
            sa.Column(
                "requested_by_id",
                UUID(as_uuid=True),
                sa.ForeignKey("users.id"),
                nullable=True,
            ),
        )
    if not _has_index("document_reviews", "ix_document_reviews_requested_by_id"):
        op.create_index(
            "ix_document_reviews_requested_by_id",
            "document_reviews",
            ["requested_by_id"],
        )


def downgrade() -> None:
    op.drop_index("ix_document_reviews_requested_by_id", table_name="document_reviews")
    op.drop_column("document_reviews", "requested_by_id")
