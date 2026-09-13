"""Record the source snapshot of every document revision.

Existing version numbers are preserved; their previous numbered snapshot is
the best available lineage for edits made before source tracking existed.
"""
from alembic import op
import sqlalchemy as sa

revision = "0156"
down_revision = "0155"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("document_revisions", sa.Column("base_revision_number", sa.Integer(), nullable=True))
    op.execute("""
        WITH lineage AS (
            SELECT id, lag(revision_number) OVER (
                PARTITION BY document_id ORDER BY revision_number
            ) AS base FROM document_revisions
        )
        UPDATE document_revisions r SET base_revision_number = lineage.base
        FROM lineage WHERE r.id = lineage.id
    """)


def downgrade():
    op.drop_column("document_revisions", "base_revision_number")
