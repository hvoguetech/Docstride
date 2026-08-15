"""Draft version pointer for specs (atlas — draft/publish workflow).

Adds ``documents.draft_revision_id`` — a staged next version built via chat (/refine) that is NOT live
until published. ``current_revision_id`` stays the ACTIVE version readers/agents/KB see; the draft head
lives here (null when there's no open draft). Publish promotes draft→current; discard drops it. Mirrors
``current_revision_id`` as a plain UUID column (no FK/relationship) to avoid mapper ambiguity. Additive
+ idempotent.

Revision ID: 0121
Revises: 0120
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0121"
down_revision = "0120"
branch_labels = None
depends_on = None


def _cols(table: str):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("documents"):
        return
    if "draft_revision_id" not in _cols("documents"):
        op.add_column("documents", sa.Column("draft_revision_id", postgresql.UUID(as_uuid=True), nullable=True))
        op.create_index("ix_documents_draft_revision_id", "documents", ["draft_revision_id"])


def downgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("documents"):
        return
    if "draft_revision_id" in _cols("documents"):
        op.drop_index("ix_documents_draft_revision_id", table_name="documents")
        op.drop_column("documents", "draft_revision_id")
