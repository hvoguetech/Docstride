"""Team roles (admin/user/customer) + per-project access confinement.

Delta on top of the 0001 baseline:

* Create the ``repository_members`` table (per-project access grants).
* Replace the Casbin role permission set with admin / user / customer, keeping the
  structural owner / agent roles. ``casbin_rule`` is created lazily by the Casbin
  adapter (it is not a SQLAlchemy model), so we create it if missing and seed it
  here as the single source of truth for role *permissions*.
* Remap existing memberships: member -> user, viewer -> customer.
* One-time backfill: grant every existing user/customer member access to all
  projects in the workspace(s) they currently belong to, so confinement does not
  lock anyone out at cutover.

Revision ID: 0002
Revises: 0001
"""

from alembic import op
import sqlalchemy as sa


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


CONTENT_OBJECTS = [
    "issues", "documents", "sections", "comments", "groups", "releases",
    "milestones", "labels", "projects", "folders", "automations", "gates",
]


def _seed_role_policies():
    """Idempotently (re)seed Casbin role permission policies."""
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS casbin_rule (
            id    SERIAL PRIMARY KEY,
            ptype VARCHAR(255),
            v0    VARCHAR(255),
            v1    VARCHAR(255),
            v2    VARCHAR(255),
            v3    VARCHAR(255),
            v4    VARCHAR(255),
            v5    VARCHAR(255)
        );
        """
    )

    # Remap existing memberships to the new role names.
    op.execute("UPDATE casbin_rule SET v1 = 'user' WHERE ptype = 'g' AND v1 = 'member';")
    op.execute("UPDATE casbin_rule SET v1 = 'customer' WHERE ptype = 'g' AND v1 = 'viewer';")

    # Drop old permission rows for every role we (re)define.
    op.execute(
        "DELETE FROM casbin_rule WHERE ptype = 'p' AND v0 IN "
        "('owner','admin','member','viewer','user','customer','agent');"
    )

    rows = []
    # owner — everything
    rows.append(("owner", "*", "*", "*"))
    # admin — full content control + member management + workspace settings
    for obj in CONTENT_OBJECTS:
        rows.append(("admin", "*", obj, "*"))
    rows += [("admin", "*", "workspace", "read"), ("admin", "*", "workspace", "update"),
             ("admin", "*", "members", "*")]
    # user — read/create/update/delete content
    for obj in CONTENT_OBJECTS:
        for act in ("read", "create", "update", "delete"):
            rows.append(("user", "*", obj, act))
    rows += [("user", "*", "documents", "review"), ("user", "*", "documents", "comment"),
             ("user", "*", "workspace", "read"), ("user", "*", "members", "read")]
    # customer — read/create/update content, NO delete
    for obj in CONTENT_OBJECTS:
        for act in ("read", "create", "update"):
            rows.append(("customer", "*", obj, act))
    rows += [("customer", "*", "documents", "review"), ("customer", "*", "documents", "comment"),
             ("customer", "*", "workspace", "read"), ("customer", "*", "members", "read")]
    # agent — read + update issues/sections/docs, create comments, read others
    for obj in ("issues", "documents", "sections"):
        for act in ("read", "update"):
            rows.append(("agent", "*", obj, act))
    rows += [("agent", "*", "comments", "read"), ("agent", "*", "comments", "create")]
    for obj in ("groups", "releases", "milestones", "labels", "workspace"):
        rows.append(("agent", "*", obj, "read"))

    casbin_rule = sa.table(
        "casbin_rule",
        sa.column("ptype", sa.String),
        sa.column("v0", sa.String),
        sa.column("v1", sa.String),
        sa.column("v2", sa.String),
        sa.column("v3", sa.String),
    )
    op.bulk_insert(
        casbin_rule,
        [{"ptype": "p", "v0": r[0], "v1": r[1], "v2": r[2], "v3": r[3]} for r in rows],
    )


def upgrade() -> None:
    # 1. Per-project access grants table.
    op.create_table(
        "repository_members",
        sa.Column("repository_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("granted_by", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["granted_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("repository_id", "user_id"),
    )
    op.create_index("ix_repository_members_user_id", "repository_members", ["user_id"])

    # 2. Role permissions (admin/user/customer + structural owner/agent).
    _seed_role_policies()

    # 3. One-time cutover backfill: preserve existing members' project access.
    #    Guarded by the empty-table check so it only runs while there are no grants
    #    yet (the cutover) and never re-adds a grant an admin later revokes.
    op.execute(
        """
        INSERT INTO repository_members (repository_id, user_id, granted_by)
        SELECT r.id, u.id, NULL
          FROM casbin_rule g
          JOIN workspaces  w ON w.slug = g.v2
          JOIN repositories r ON r.workspace_id = w.id
          JOIN users        u ON u.username = g.v0
         WHERE g.ptype = 'g'
           AND g.v1 IN ('user', 'customer')
           AND NOT EXISTS (SELECT 1 FROM repository_members)
        ON CONFLICT (repository_id, user_id) DO NOTHING;
        """
    )


def downgrade() -> None:
    # Revert role-name remap (best effort) and drop the grants table. Deleted
    # legacy permission rows are not restored — re-running upgrade reseeds them.
    op.execute("UPDATE casbin_rule SET v1 = 'member' WHERE ptype = 'g' AND v1 = 'user';")
    op.execute("UPDATE casbin_rule SET v1 = 'viewer' WHERE ptype = 'g' AND v1 = 'customer';")
    op.drop_index("ix_repository_members_user_id", table_name="repository_members")
    op.drop_table("repository_members")
