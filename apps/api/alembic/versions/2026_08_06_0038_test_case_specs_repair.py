"""Create test_case_specs on adopted DBs that are missing it (baseline-only table).

The baseline migration (0001) creates ``test_case_specs``, but the production DB was
adopted into Alembic by *stamping* the baseline as applied WITHOUT running its DDL
(its schema predates Alembic — see the "prod DB Alembic-adopted" note). Any table that
lives ONLY in the baseline and was absent from that frozen legacy schema is therefore
missing in prod. A diff of prod's ``information_schema`` against ``Base.metadata`` found
``test_case_specs`` to be the *sole* such table.

Symptom: POST /repos/{o}/{r}/documents/{id}/extract-from-body → 500 "Database error"
(``persist_extraction`` queries ``TestCaseSpec`` → ``UndefinedTable: relation
"test_case_specs" does not exist``).

This migration creates the table idempotently:
  * a no-op wherever the baseline already created it (fresh/CI/dev DBs), and
  * a real create on adopted DBs (prod).
DDL mirrors the baseline exactly (columns, FK/PK/index names). Downgrade is a no-op:
the table is owned by the baseline (0001), so 0038 must not drop it.

Revision ID: 0038
Revises: 0037
"""

from alembic import op
import sqlalchemy as sa


revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("test_case_specs"):
        return  # baseline (0001) already created it — reconciliation not needed here
    op.create_table(
        "test_case_specs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("section_id", sa.UUID(), nullable=True),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("steps", sa.Text(), nullable=True),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("source_span", sa.Text(), nullable=True),
        sa.Column("acceptance_criterion_id", sa.UUID(), nullable=True),
        sa.Column("bound_test_identifier", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("authored_by_type", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["acceptance_criterion_id"], ["acceptance_criteria.id"],
            name=op.f("fk_test_case_specs_acceptance_criterion_id_acceptance_criteria"), ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"],
            name=op.f("fk_test_case_specs_document_id_documents"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["repository_id"], ["repositories.id"],
            name=op.f("fk_test_case_specs_repository_id_repositories"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["section_id"], ["spec_sections.id"],
            name=op.f("fk_test_case_specs_section_id_spec_sections"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_test_case_specs")),
    )
    op.create_index(op.f("ix_test_case_specs_acceptance_criterion_id"), "test_case_specs", ["acceptance_criterion_id"])
    op.create_index(op.f("ix_test_case_specs_bound_test_identifier"), "test_case_specs", ["bound_test_identifier"])
    op.create_index(op.f("ix_test_case_specs_document_id"), "test_case_specs", ["document_id"])
    op.create_index("ix_test_case_specs_document_status", "test_case_specs", ["document_id", "status"])
    op.create_index(op.f("ix_test_case_specs_id"), "test_case_specs", ["id"])
    op.create_index(op.f("ix_test_case_specs_repository_id"), "test_case_specs", ["repository_id"])
    op.create_index(op.f("ix_test_case_specs_section_id"), "test_case_specs", ["section_id"])


def downgrade() -> None:
    # No-op: test_case_specs is owned by the baseline (0001). This migration only
    # reconciles adopted DBs that never ran the baseline DDL, so it must not drop
    # the table on downgrade (that would delete a baseline table on fresh DBs).
    pass
