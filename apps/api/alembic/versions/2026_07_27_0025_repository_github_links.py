"""Many GitHub repos per platform project (repository_github_links).

Revision ID: 0025
Revises: 0024
"""

from alembic import op
import sqlalchemy as sa


revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "repository_github_links",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("github_owner", sa.String(length=255), nullable=False),
        sa.Column("github_repo", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"],
                                name=op.f("fk_repository_github_links_repository_id_repositories"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_repository_github_links")),
        sa.UniqueConstraint("repository_id", "github_owner", "github_repo",
                            name="uq_repository_github_link"),
    )
    op.create_index(op.f("ix_repository_github_links_id"), "repository_github_links", ["id"])
    op.create_index(op.f("ix_repository_github_links_repository_id"),
                    "repository_github_links", ["repository_id"])


def downgrade() -> None:
    op.drop_table("repository_github_links")
