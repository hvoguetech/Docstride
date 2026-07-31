"""Engineering Memory — typed knowledge units + record link on run_lessons (atlas #519/#520).

Additive: a reflect run now distils typed UNITS (decision/root_cause/pattern/gotcha/…) alongside
the legacy plain lessons, each optionally linked to its parent Engineering Memory Record (a
Document(context_type=decision)). Two nullable/defaulted columns — existing rows stay valid as
unit_type='lesson' with a NULL record.

Revision ID: 0085
Revises: 0084
"""

from alembic import op
import sqlalchemy as sa


revision = "0085"
down_revision = "0084"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "run_lessons",
        sa.Column("unit_type", sa.String(length=20), server_default="lesson", nullable=False),
    )
    op.add_column(
        "run_lessons",
        sa.Column("record_document_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_run_lessons_record_document_id_documents"),
        "run_lessons", "documents",
        ["record_document_id"], ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_run_lessons_record_document_id"), "run_lessons", ["record_document_id"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_run_lessons_record_document_id"), table_name="run_lessons")
    op.drop_constraint(
        op.f("fk_run_lessons_record_document_id_documents"), "run_lessons", type_="foreignkey",
    )
    op.drop_column("run_lessons", "record_document_id")
    op.drop_column("run_lessons", "unit_type")
