"""term_definitions — first-class authored glossary definitions (atlas #642, part of #629).

The human-authored source of truth for what a glossary term means (the extracted graph glossary has labels
only). Referenced inline from PRDs via [[Term]]; workspace-scoped. status suggested|verified. Additive +
idempotent.

Revision ID: 0126
Revises: 0125
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0126"
down_revision = "0125"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("term_definitions"):
        return
    op.create_table(
        "term_definitions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("term_id", sa.String(300), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="suggested"),
        sa.Column("authored_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("workspace_id", "term_id", name="uq_term_definition_ws_term"),
    )
    op.create_index("ix_term_definitions_workspace_id", "term_definitions", ["workspace_id"])


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_term_definitions_workspace_id")
    op.drop_table("term_definitions")
