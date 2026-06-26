"""Per-workspace, owner-editable role policies for admin/user/customer.

Until now the team-role permissions were GLOBAL Casbin policies (workspace='*'),
shared across every tenant. To let a workspace owner tailor permissions for their
workspace without affecting others, the editable roles become PER-WORKSPACE:

  * seed each existing workspace with the default matrix (explicit actions), then
  * drop the global '*' policies for admin/user/customer.

owner/agent stay global '*' (structural, not editable). Keep in sync with
app/rbac/enforcer.py (default_role_permissions / seed_workspace_roles).

Revision ID: 0005
Revises: 0004
"""

from alembic import op
from sqlalchemy import text


revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


CONTENT_OBJECTS = [
    "issues", "documents", "sections", "comments", "groups", "releases",
    "milestones", "labels", "projects", "folders", "automations", "gates",
]


def _default_perms():
    admin = {r: ["read", "create", "update", "delete"] for r in CONTENT_OBJECTS}
    admin["workspace"] = ["read", "update"]
    admin["members"] = ["read", "create", "update", "delete"]
    user = {r: ["read", "create", "update", "delete"] for r in CONTENT_OBJECTS}
    user["workspace"] = ["read"]
    user["members"] = ["read"]
    customer = {r: ["read", "create", "update"] for r in CONTENT_OBJECTS}
    customer["workspace"] = ["read"]
    customer["members"] = ["read"]
    return {"admin": admin, "user": user, "customer": customer}


def upgrade() -> None:
    conn = op.get_bind()
    slugs = [row[0] for row in conn.execute(text("SELECT slug FROM workspaces")).fetchall()]

    defaults = _default_perms()
    rows = []
    for slug in slugs:
        for role, perms in defaults.items():
            for res, acts in perms.items():
                for act in acts:
                    rows.append((role, slug, res, act))
            # Non-matrix extras preserved for every editable role.
            rows.append((role, slug, "documents", "review"))
            rows.append((role, slug, "documents", "comment"))

    ins = text(
        "INSERT INTO casbin_rule (ptype, v0, v1, v2, v3) "
        "SELECT 'p', :r, :s, :o, :a "
        "WHERE NOT EXISTS (SELECT 1 FROM casbin_rule WHERE ptype='p' "
        "AND v0=:r AND v1=:s AND v2=:o AND v3=:a)"
    )
    for (role, slug, res, act) in rows:
        conn.execute(ins, {"r": role, "s": slug, "o": res, "a": act})

    # Drop the global '*' policies for the now per-workspace editable roles.
    conn.execute(
        text(
            "DELETE FROM casbin_rule WHERE ptype='p' "
            "AND v0 IN ('admin','user','customer') AND v1='*'"
        )
    )


def downgrade() -> None:
    conn = op.get_bind()
    # Restore the global '*' defaults (admin uses act='*' as before) ...
    conn.execute(text("DELETE FROM casbin_rule WHERE ptype='p' AND v0 IN ('admin','user','customer') AND v1='*'"))
    restore = []
    for obj in CONTENT_OBJECTS:
        restore.append(("admin", "*", obj, "*"))
    restore += [("admin", "*", "workspace", "read"), ("admin", "*", "workspace", "update"),
                ("admin", "*", "members", "*")]
    for obj in CONTENT_OBJECTS:
        for act in ["read", "create", "update", "delete"]:
            restore.append(("user", "*", obj, act))
    restore += [("user", "*", "documents", "review"), ("user", "*", "documents", "comment"),
                ("user", "*", "workspace", "read"), ("user", "*", "members", "read")]
    for obj in CONTENT_OBJECTS:
        for act in ["read", "create", "update"]:
            restore.append(("customer", "*", obj, act))
    restore += [("customer", "*", "documents", "review"), ("customer", "*", "documents", "comment"),
                ("customer", "*", "workspace", "read"), ("customer", "*", "members", "read")]
    ins = text("INSERT INTO casbin_rule (ptype, v0, v1, v2, v3) VALUES ('p', :r, :w, :o, :a)")
    for (role, ws, obj, act) in restore:
        conn.execute(ins, {"r": role, "w": ws, "o": obj, "a": act})
    # ... and remove the per-workspace editable rows.
    conn.execute(text(
        "DELETE FROM casbin_rule WHERE ptype='p' "
        "AND v0 IN ('admin','user','customer') AND v1 <> '*'"
    ))
