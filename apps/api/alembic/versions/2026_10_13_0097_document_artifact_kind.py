"""documents.artifact_kind — typed artifacts (markdown | mermaid | datamodel | mockup | excalidraw).

Additive + idempotent. Every existing document becomes ``markdown`` via the server default, so
nothing about current specs changes. The kind decides which editor the web app opens and whether
the spec pipeline (structure lint, scoring, extraction) runs — only ``markdown`` documents are specs.

Revision ID: 0097
Revises: 0096
"""

from alembic import op
import sqlalchemy as sa


revision = "0097"
down_revision = "0096"
branch_labels = None
depends_on = None


def _has_column(table: str, col: str) -> bool:
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns(table))


def _has_index(table: str, name: str) -> bool:
    return any(i["name"] == name for i in sa.inspect(op.get_bind()).get_indexes(table))


def upgrade() -> None:
    if not _has_column("documents", "artifact_kind"):
        op.add_column(
            "documents",
            sa.Column("artifact_kind", sa.String(32), nullable=False, server_default="markdown"),
        )
    if not _has_index("documents", "ix_documents_artifact_kind"):
        op.create_index("ix_documents_artifact_kind", "documents", ["artifact_kind"])


def downgrade() -> None:
    if _has_index("documents", "ix_documents_artifact_kind"):
        op.drop_index("ix_documents_artifact_kind", table_name="documents")
    if _has_column("documents", "artifact_kind"):
        op.drop_column("documents", "artifact_kind")
