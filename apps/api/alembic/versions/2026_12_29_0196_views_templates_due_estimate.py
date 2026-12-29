"""Issue due dates and estimates, issue templates, and saved views (which can be starred).

Revision ID: 0196
Revises: 0195
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0196"
down_revision = "0195"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)


def _created_at():
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.add_column("issues", sa.Column("due_date", sa.Date(), nullable=True))
    op.add_column("issues", sa.Column("estimate", sa.Integer(), nullable=True))
    op.create_index("ix_issues_due_date", "issues", ["due_date"])

    op.create_table(
        "issue_templates",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("repository_id", UUID, sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("title", sa.String(255), nullable=False, server_default=""),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("type", sa.String(20), nullable=False, server_default="task"),
        sa.Column("priority", sa.String(10), nullable=False, server_default="normal"),
        sa.Column("estimate", sa.Integer(), nullable=True),
        sa.Column("label_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("created_by_id", UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        _created_at(),
        sa.UniqueConstraint("repository_id", "name", name="uq_issue_templates_repo_name"),
    )
    op.create_index("ix_issue_templates_repository_id", "issue_templates", ["repository_id"])

    op.create_table(
        "saved_views",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("repository_id", UUID, sa.ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("filters", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("shared", sa.Boolean(), nullable=False, server_default="false"),
        _created_at(),
    )
    op.create_index("ix_saved_views_repository_id", "saved_views", ["repository_id"])
    op.create_index("ix_saved_views_owner_id", "saved_views", ["owner_id"])

    op.add_column("user_favorites", sa.Column("view_id", UUID, nullable=True))
    op.create_foreign_key("fk_user_favorites_view", "user_favorites", "saved_views",
                          ["view_id"], ["id"], ondelete="CASCADE")
    op.create_unique_constraint("uq_user_favorites_user_view", "user_favorites", ["user_id", "view_id"])
    _kinds("'issue', 'repository', 'view'")


def _kinds(values: str) -> None:
    # Looked up rather than named: the constraint's name depends on the naming convention it was made with.
    op.execute("""
        DO $$ DECLARE c text; BEGIN
          FOR c IN SELECT conname FROM pg_constraint
                   WHERE conrelid = 'user_favorites'::regclass AND contype = 'c'
                     AND pg_get_constraintdef(oid) LIKE '%kind%'
          LOOP EXECUTE format('ALTER TABLE user_favorites DROP CONSTRAINT %I', c); END LOOP;
        END $$;
    """)
    op.execute(f"ALTER TABLE user_favorites ADD CONSTRAINT ck_user_favorites_kind CHECK (kind IN ({values}))")


def downgrade() -> None:
    op.execute("DELETE FROM user_favorites WHERE kind = 'view'")
    _kinds("'issue', 'repository'")
    op.drop_constraint("uq_user_favorites_user_view", "user_favorites", type_="unique")
    op.drop_constraint("fk_user_favorites_view", "user_favorites", type_="foreignkey")
    op.drop_column("user_favorites", "view_id")
    op.drop_table("saved_views")
    op.drop_table("issue_templates")
    op.drop_index("ix_issues_due_date", table_name="issues")
    op.drop_column("issues", "estimate")
    op.drop_column("issues", "due_date")
