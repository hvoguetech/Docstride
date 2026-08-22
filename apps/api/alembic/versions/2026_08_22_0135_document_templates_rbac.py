"""Add the `document_templates` resource to the per-workspace role matrix.

`document_templates` became a governed resource in the roles/permissions matrix (it was
previously owner-only, invisible to the matrix). New workspaces get it from
enforcer.default_role_permissions / seed_workspace_roles; this migration BACKFILLS existing
workspaces so the matrix shows it (and enforcement works) without waiting for a re-seed:

  * per workspace: admin → read/create/update/delete; user → read; customer → read
  * global structural: agent → read (agents discover the effective structure)

Owner stays global `*` (unaffected). Idempotent (NOT EXISTS guard). Keep in sync with
app/rbac/enforcer.py (default_role_permissions / _setup_default_policies / MATRIX_RESOURCES).

Revision ID: 0135
Revises: 0134
"""

from alembic import op
from sqlalchemy import text


revision = "0135"
down_revision = "0134"
branch_labels = None
depends_on = None

RESOURCE = "document_templates"
# (role, actions) per editable role — mirrors enforcer.default_role_permissions for this resource.
_ROLE_ACTIONS = {
    "admin": ["read", "create", "update", "delete"],
    "user": ["read"],
    "customer": ["read"],
}


def upgrade() -> None:
    conn = op.get_bind()
    slugs = [row[0] for row in conn.execute(text("SELECT slug FROM workspaces")).fetchall()]

    ins = text(
        "INSERT INTO casbin_rule (ptype, v0, v1, v2, v3) "
        "SELECT 'p', :r, :s, :o, :a "
        "WHERE NOT EXISTS (SELECT 1 FROM casbin_rule WHERE ptype='p' "
        "AND v0=:r AND v1=:s AND v2=:o AND v3=:a)"
    )
    for slug in slugs:
        for role, acts in _ROLE_ACTIONS.items():
            for act in acts:
                conn.execute(ins, {"r": role, "s": slug, "o": RESOURCE, "a": act})

    # Global agent read (workspace '*'), matching _setup_default_policies.
    conn.execute(ins, {"r": "agent", "s": "*", "o": RESOURCE, "a": "read"})


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(text(
        "DELETE FROM casbin_rule WHERE ptype='p' AND v2=:o "
        "AND (v0 IN ('admin','user','customer') OR (v0='agent' AND v1='*'))"
    ), {"o": RESOURCE})
