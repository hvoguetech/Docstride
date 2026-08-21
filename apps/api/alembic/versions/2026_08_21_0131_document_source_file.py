"""documents.source_file — provenance for an uploaded original file (atlas #649).

When a Document is ingested from an upload, the raw file is kept in object_store and this JSONB records
{blob_key, name, mime, size, status, parser, parsed_at, error} so the async parse can run off-request and
the original can be re-parsed / downloaded. Additive + idempotent.

Revision ID: 0131
Revises: 0130
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0131"
down_revision = "0130"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns("documents")}
    if "source_file" not in cols:
        op.add_column("documents", sa.Column("source_file", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "source_file")
