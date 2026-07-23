"""issue_document primary spec + linked revision (atlas #355)

Adds link-lifecycle governance columns to the issue_documents join:
  * is_primary — the one link per issue whose spec drives the AC close-gate (a partial
    unique index enforces at most one primary per issue).
  * linked_revision_id — the primary doc's revision at the time it was made primary, so
    staleness (doc revised since) can be flagged.

Additive + idempotent-guarded (safe on a fresh CI DB and on the Alembic-adopted prod DB).

Revision ID: 0056
Revises: 0055
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None

_TABLE = "issue_documents"


def _columns() -> set:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table(_TABLE):
        return set()
    return {c["name"] for c in insp.get_columns(_TABLE)}


def _indexes() -> set:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table(_TABLE):
        return set()
    return {i["name"] for i in insp.get_indexes(_TABLE)}


def upgrade() -> None:
    cols = _columns()
    if not cols:
        return  # table not present (shouldn't happen); nothing to alter

    if "is_primary" not in cols:
        op.add_column(
            _TABLE,
            sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        )
    if "linked_revision_id" not in cols:
        op.add_column(_TABLE, sa.Column("linked_revision_id", UUID(as_uuid=True), nullable=True))
        op.create_foreign_key(
            "fk_issue_documents_linked_revision",
            _TABLE, "document_revisions",
            ["linked_revision_id"], ["id"], ondelete="SET NULL",
        )

    # At most one primary spec per issue.
    if "uq_issue_documents_one_primary" not in _indexes():
        op.create_index(
            "uq_issue_documents_one_primary", _TABLE, ["issue_id"],
            unique=True, postgresql_where=sa.text("is_primary"),
        )


def downgrade() -> None:
    if "uq_issue_documents_one_primary" in _indexes():
        op.drop_index("uq_issue_documents_one_primary", table_name=_TABLE)
    cols = _columns()
    if "linked_revision_id" in cols:
        try:
            op.drop_constraint("fk_issue_documents_linked_revision", _TABLE, type_="foreignkey")
        except Exception:
            pass
        op.drop_column(_TABLE, "linked_revision_id")
    if "is_primary" in cols:
        op.drop_column(_TABLE, "is_primary")
