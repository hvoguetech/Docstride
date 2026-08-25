"""document scaffold provenance (distinguish generated vs authored + safe regen)

Marks product-scaffold-generated docs so the app can (a) distinguish them from human-authored
content and (b) regenerate them non-destructively. ``scaffold_key`` = the template path (its
presence means "generated"); ``scaffold_version`` = the template version that last wrote it;
``scaffold_hash`` = sha256 of the content the scaffold last wrote (a later user edit changes the
current content but NOT this hash, so a mismatch = user-authored-over = never overwrite).

Revision ID: 0147
Revises: 0146
Create Date: 2026-08-25
"""

from alembic import op
import sqlalchemy as sa


revision = "0147"
down_revision = "0146"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("scaffold_key", sa.String(length=255), nullable=True))
    op.add_column("documents", sa.Column("scaffold_version", sa.String(length=40), nullable=True))
    op.add_column("documents", sa.Column("scaffold_hash", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "scaffold_hash")
    op.drop_column("documents", "scaffold_version")
    op.drop_column("documents", "scaffold_key")
