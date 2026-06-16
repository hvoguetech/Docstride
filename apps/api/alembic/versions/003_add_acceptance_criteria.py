"""Add spec_sections, document_chunks, and acceptance_criteria tables

Revision ID: 003
Revises: 002
Create Date: 2026-06-09 00:00:00.000000

Note: this project provisions its schema from the SQLAlchemy models via
``create_all`` (see app.core.database.provision_schema), NOT via this alembic chain,
which is out of sync with the models. These migrations were never applied anywhere,
so editing them is safe.

Originally this migration created ``acceptance_criteria`` with an FK to
``spec_sections.id`` — a table no migration ever creates — so ``alembic upgrade head``
errored on a missing relation. To de-fang that, ``spec_sections`` (the FK target) and
its sibling ``document_chunks`` are now created here, BEFORE ``acceptance_criteria``,
and every create_table is guarded so it's a no-op if the table already exists (e.g.
when create_all built it first). Definitions mirror app.models.document.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects.postgresql import UUID, ENUM

# revision identifiers, used by Alembic.
revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    """True if ``name`` already exists — lets create_table calls stay idempotent."""
    return inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    # ── spec_sections (FK target for acceptance_criteria) ──
    # Must exist BEFORE acceptance_criteria, or its FK fails on a missing relation.
    if not _has_table("spec_sections"):
        op.create_table(
            "spec_sections",
            sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            sa.Column("document_id", UUID(as_uuid=True), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("title", sa.String(500), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("status", sa.String(20), nullable=False, server_default="not_started"),
            sa.Column("assigned_agent", sa.String(100), nullable=True),
            sa.Column("linked_issue_id", UUID(as_uuid=True), sa.ForeignKey("issues.id", ondelete="SET NULL"), nullable=True),
            sa.Column("linked_pr_url", sa.String(500), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )

    # ── document_chunks (sibling spec-system table; safe to provision here) ──
    if not _has_table("document_chunks"):
        op.create_table(
            "document_chunks",
            sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            sa.Column("document_id", UUID(as_uuid=True), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("revision_id", UUID(as_uuid=True), sa.ForeignKey("document_revisions.id", ondelete="CASCADE"), nullable=True, index=True),
            sa.Column("chunk_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("heading", sa.String(500), nullable=True),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )

    # ── acceptance_criteria (depends on spec_sections, created above) ──
    # Create enum types (checkfirst => no error if they already exist).
    ac_category = ENUM("functional", "performance", "security", "ux", name="ac_category", create_type=False)
    ac_status = ENUM("not_met", "met", "waived", name="ac_status", create_type=False)
    ac_category.create(op.get_bind(), checkfirst=True)
    ac_status.create(op.get_bind(), checkfirst=True)

    if not _has_table("acceptance_criteria"):
        op.create_table(
            "acceptance_criteria",
            sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
            sa.Column("section_id", UUID(as_uuid=True), sa.ForeignKey("spec_sections.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("category", ac_category, nullable=False, server_default="functional"),
            sa.Column("status", ac_status, nullable=False, server_default="not_met"),
            sa.Column("verified_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("evidence", sa.Text(), nullable=True),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )


def downgrade() -> None:
    if _has_table("acceptance_criteria"):
        op.drop_table("acceptance_criteria")
    sa.Enum(name="ac_category").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="ac_status").drop(op.get_bind(), checkfirst=True)
    if _has_table("document_chunks"):
        op.drop_table("document_chunks")
    if _has_table("spec_sections"):
        op.drop_table("spec_sections")
