"""Document-type structure templates — the per-type structure the linter checks against (atlas #372).

Idempotent create: no-op where the table already exists (fresh/CI DBs via a future baseline), a real
create on the adopted prod DB. Additive only.

Revision ID: 0058
Revises: 0057
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("document_templates"):
        return
    op.create_table(
        "document_templates",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("category_slug", sa.String(length=80), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False, server_default="workspace"),
        sa.Column("workspace_id", sa.UUID(), nullable=True),
        sa.Column("repository_id", sa.UUID(), nullable=True),
        sa.Column("body_md", sa.Text(), nullable=False, server_default=""),
        sa.Column("sections", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"],
                                name=op.f("fk_document_templates_workspace_id_workspaces"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_document_templates_repository_id_repositories"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"],
                                name=op.f("fk_document_templates_created_by_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_templates")),
        sa.UniqueConstraint("category_slug", "scope", "workspace_id", "repository_id",
                            name="uq_document_template_scope"),
    )
    op.create_index(op.f("ix_document_templates_id"), "document_templates", ["id"])
    op.create_index(op.f("ix_document_templates_category_slug"), "document_templates", ["category_slug"])
    op.create_index(op.f("ix_document_templates_workspace_id"), "document_templates", ["workspace_id"])
    op.create_index(op.f("ix_document_templates_repository_id"), "document_templates", ["repository_id"])


def downgrade() -> None:
    if _has_table("document_templates"):
        op.drop_table("document_templates")
