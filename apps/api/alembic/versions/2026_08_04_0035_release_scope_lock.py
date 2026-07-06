"""Release owner + scope lock + scope-event audit trail.

Adds the Release Owner (owner_id), a started_at baseline for scope-creep reporting,
a scope_locked freeze flag (+ scope_locked_at), the release_events audit table for
lock/open/started transitions, and issues.release_added_at (when an issue entered its
current release's scope). All additive/nullable; scope_locked defaults false.

Revision ID: 0035
Revises: 0034
"""

from alembic import op
import sqlalchemy as sa


revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Release: owner, start baseline, scope lock
    op.add_column("releases", sa.Column("owner_id", sa.UUID(), nullable=True))
    op.add_column("releases", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("releases", sa.Column("scope_locked", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    op.add_column("releases", sa.Column("scope_locked_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f("ix_releases_owner_id"), "releases", ["owner_id"])
    op.create_foreign_key(
        op.f("fk_releases_owner_id_users"),
        "releases", "users", ["owner_id"], ["id"], ondelete="SET NULL",
    )

    # Issue: when it entered its current release's scope
    op.add_column("issues", sa.Column("release_added_at", sa.DateTime(timezone=True), nullable=True))

    # Release-level lock/open/started audit trail
    op.create_table(
        "release_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("release_id", sa.UUID(), nullable=False),
        sa.Column("event_type", sa.String(length=20), nullable=False),
        sa.Column("actor_id", sa.UUID(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["release_id"], ["releases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_release_events_release_id"), "release_events", ["release_id"])
    op.create_index(op.f("ix_release_events_event_type"), "release_events", ["event_type"])
    op.create_index(op.f("ix_release_events_created_at"), "release_events", ["created_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_release_events_created_at"), table_name="release_events")
    op.drop_index(op.f("ix_release_events_event_type"), table_name="release_events")
    op.drop_index(op.f("ix_release_events_release_id"), table_name="release_events")
    op.drop_table("release_events")
    op.drop_column("issues", "release_added_at")
    op.drop_constraint(op.f("fk_releases_owner_id_users"), "releases", type_="foreignkey")
    op.drop_index(op.f("ix_releases_owner_id"), table_name="releases")
    op.drop_column("releases", "scope_locked_at")
    op.drop_column("releases", "scope_locked")
    op.drop_column("releases", "started_at")
    op.drop_column("releases", "owner_id")
