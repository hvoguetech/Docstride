"""Linked PR spec provenance — spec_document_id + spec_revision_id (atlas #180).

Stamp each linked PR with the spec document + revision it was built against, so
"which PRs shipped against spec X rev N?" and "was this PR merged against a stale
spec?" become direct queries (mirrors AgentRun.spec_revision_id). Both columns are
nullable — PRs on an issue with no linked spec, or linked before this shipped, stay
NULL. FKs are ON DELETE SET NULL so deleting a spec/revision never removes the PR link.

Revision ID: 0034
Revises: 0033
"""

from alembic import op
import sqlalchemy as sa


revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("linked_pull_requests", sa.Column("spec_document_id", sa.UUID(), nullable=True))
    op.add_column("linked_pull_requests", sa.Column("spec_revision_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_linked_pull_requests_spec_document_id_documents"),
        "linked_pull_requests", "documents", ["spec_document_id"], ["id"], ondelete="SET NULL",
    )
    op.create_foreign_key(
        op.f("fk_linked_pull_requests_spec_revision_id_document_revisions"),
        "linked_pull_requests", "document_revisions", ["spec_revision_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_linked_pull_requests_spec_revision_id"),
        "linked_pull_requests", ["spec_revision_id"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_linked_pull_requests_spec_revision_id"), table_name="linked_pull_requests")
    op.drop_constraint(
        op.f("fk_linked_pull_requests_spec_revision_id_document_revisions"),
        "linked_pull_requests", type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_linked_pull_requests_spec_document_id_documents"),
        "linked_pull_requests", type_="foreignkey",
    )
    op.drop_column("linked_pull_requests", "spec_revision_id")
    op.drop_column("linked_pull_requests", "spec_document_id")
