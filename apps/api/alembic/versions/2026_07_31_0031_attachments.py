"""Attachments — files uploaded to comments & bodies (atlas #156).

A blob in object storage + a metadata row, polymorphically linked to its source
(issue_comment | doc_comment | issue_body | spec_body) once the comment/body is
saved. Mirrors the mentions source_type/source_id pattern.

Revision ID: 0031
Revises: 0030
"""

from alembic import op
import sqlalchemy as sa


revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "attachments",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("uploader_id", sa.UUID(), nullable=True),
        # File metadata.
        sa.Column("filename", sa.String(length=512), nullable=False),
        sa.Column("content_type", sa.String(length=255), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_image", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("blob_key", sa.String(length=1024), nullable=False),
        # Polymorphic source link — NULL until the comment/body is saved.
        sa.Column("source_type", sa.String(length=32), nullable=True),
        sa.Column("source_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_attachments_repository_id_repositories"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["uploader_id"], ["users.id"],
                                name=op.f("fk_attachments_uploader_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_attachments")),
    )
    op.create_index(op.f("ix_attachments_id"), "attachments", ["id"])
    op.create_index(op.f("ix_attachments_repository_id"), "attachments", ["repository_id"])
    # Fetch all attachments for a given comment/body.
    op.create_index("ix_attachments_source", "attachments", ["source_type", "source_id"])


def downgrade() -> None:
    op.drop_index("ix_attachments_source", table_name="attachments")
    op.drop_index(op.f("ix_attachments_repository_id"), table_name="attachments")
    op.drop_index(op.f("ix_attachments_id"), table_name="attachments")
    op.drop_table("attachments")
