"""Add requested_by_id to document_reviews

Records which user requested a review (previously dropped on the floor —
request_review knew current_user but never persisted it).

Revision ID: 005
Revises: 004
Create Date: 2026-06-09 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

# revision identifiers, used by Alembic.
revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "document_reviews",
        sa.Column(
            "requested_by_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_document_reviews_requested_by_id",
        "document_reviews",
        ["requested_by_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_document_reviews_requested_by_id", table_name="document_reviews")
    op.drop_column("document_reviews", "requested_by_id")
