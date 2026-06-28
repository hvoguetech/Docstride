"""Add stable per-document ref to acceptance_criteria (AC-1, AC-2, ...).

The ref is a short, human-readable, stable identifier per acceptance criterion,
numbered across a document's sections. It is assigned once at creation and never
renumbered — test cases bind to it (@verifies("AC-3")) and the traceability UI
points at it. The UUID id remains the canonical key.

Revision ID: 0012
Revises: 0011
"""

from alembic import op
import sqlalchemy as sa


revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("acceptance_criteria", sa.Column("ref", sa.Text(), nullable=True))
    op.create_index("ix_acceptance_criteria_ref", "acceptance_criteria", ["ref"])

    # Backfill existing rows: number per document by (section position, ac position).
    op.execute(
        """
        WITH ordered AS (
          SELECT ac.id AS ac_id,
                 'AC-' || ROW_NUMBER() OVER (
                     PARTITION BY s.document_id
                     ORDER BY s.position, ac.position, ac.created_at
                 ) AS new_ref
          FROM acceptance_criteria ac
          JOIN spec_sections s ON s.id = ac.section_id
        )
        UPDATE acceptance_criteria ac
        SET ref = ordered.new_ref
        FROM ordered
        WHERE ac.id = ordered.ac_id;
        """
    )


def downgrade() -> None:
    op.drop_index("ix_acceptance_criteria_ref", table_name="acceptance_criteria")
    op.drop_column("acceptance_criteria", "ref")
