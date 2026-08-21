"""workspaces.doc_parser — default document parser for a workspace (atlas #652).

'docling' (default) or 'ai' (LLM/Claude document parse); a per-doc Re-parse can override. Additive +
idempotent.

Revision ID: 0134
Revises: 0133
"""

from alembic import op
import sqlalchemy as sa


revision = "0134"
down_revision = "0133"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns("workspaces")}
    if "doc_parser" not in cols:
        op.add_column("workspaces", sa.Column("doc_parser", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("workspaces", "doc_parser")
