"""PDF annotations (DMS content-capture: PDF manager overlay + burn-in).

Creates pdf_annotations (overlay layer keyed to a file asset + page + normalized rect). Additive
+ idempotent.

Revision ID: 0094
Revises: 0093
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0094"
down_revision = "0093"
branch_labels = None
depends_on = None


def _insp():
    return sa.inspect(op.get_bind())


def upgrade() -> None:
    if _insp().has_table("pdf_annotations"):
        return
    op.create_table(
        "pdf_annotations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("file_asset_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("file_assets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=True),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=20), nullable=False, server_default="note"),
        sa.Column("x", sa.Float(), nullable=False, server_default="0"),
        sa.Column("y", sa.Float(), nullable=False, server_default="0"),
        sa.Column("w", sa.Float(), nullable=False, server_default="0"),
        sa.Column("h", sa.Float(), nullable=False, server_default="0"),
        sa.Column("color", sa.String(length=16), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("author_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_pdf_annotations_id", "pdf_annotations", ["id"])
    op.create_index("ix_pdf_annotations_file_asset_id", "pdf_annotations", ["file_asset_id"])
    op.create_index("ix_pdf_annotations_author_id", "pdf_annotations", ["author_id"])


def downgrade() -> None:
    if _insp().has_table("pdf_annotations"):
        op.drop_table("pdf_annotations")
