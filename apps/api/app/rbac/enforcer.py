"""Casbin enforcer setup with SQLAlchemy adapter."""

import os
import casbin
from casbin_sqlalchemy_adapter import Adapter
from ..core.config import settings

_enforcer = None


def get_enforcer():
    global _enforcer
    if _enforcer is None:
        adapter = Adapter(settings.DATABASE_URL)
        model_path = os.path.join(os.path.dirname(__file__), "model.conf")
        _enforcer = casbin.Enforcer(model_path, adapter)

        if len(_enforcer.get_policy()) == 0:
            _setup_default_policies(_enforcer)

    return _enforcer


# Content resources a team member can act on. Member-management and workspace
# settings are handled separately below because they carry different guarantees.
CONTENT_OBJECTS = [
    "issues", "documents", "sections", "comments", "groups", "releases",
    "milestones", "labels", "projects", "folders", "automations", "gates",
]

# Team roles whose permissions are PER-WORKSPACE and editable by the workspace
# owner. owner/agent are structural and remain global ("*"), not editable.
EDITABLE_ROLES = ["admin", "user", "customer"]

# Rows / columns of the editable permission matrix.
MATRIX_RESOURCES = CONTENT_OBJECTS + ["workspace", "members"]
MATRIX_ACTIONS = ["read", "create", "update", "delete"]

# Non-matrix grants always attached to every editable role (document sign-off /
# commenting). Preserved across edits since they aren't part of MATRIX_ACTIONS.
_DOC_EXTRAS = [("documents", "review"), ("documents", "comment")]

# Minimum permissions a role must always keep — an owner cannot remove these, so
# the workspace can never be left unmanageable.
ROLE_INVARIANTS = {
    "admin": {
        "members": ["read", "create", "update", "delete"],
        "workspace": ["read", "update"],
    },
}


def default_role_permissions():
    """The seed matrix (resource -> actions) for each editable role."""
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


def _setup_default_policies(e):
    """Seed the GLOBAL structural roles (owner, agent).

    Editable team roles (admin/user/customer) are seeded PER WORKSPACE — see
    seed_workspace_roles, called on workspace creation and by the 0005 migration.
    Keep owner/agent in sync with the migrations so fresh and deployed DBs match.
    """
    # Owner — everything (workspace creator)
    e.add_policy("owner", "*", "*", "*")

    # Agent — read + update issues/sections/docs, create comments
    for obj in ["issues", "documents", "sections"]:
        for act in ["read", "update"]:
            e.add_policy("agent", "*", obj, act)
    e.add_policy("agent", "*", "comments", "read")
    e.add_policy("agent", "*", "comments", "create")
    for obj in ["groups", "releases", "milestones", "labels", "workspace"]:
        e.add_policy("agent", "*", obj, "read")

    e.save_policy()


def seed_workspace_roles(slug: str, overwrite: bool = False):
    """Seed (or reset) the per-workspace policies for the editable roles.

    Idempotent: skips roles that already have policies for this workspace unless
    ``overwrite`` is set. Called on workspace creation; also a lazy safety net.
    """
    e = get_enforcer()
    defaults = default_role_permissions()
    changed = False
    for role in EDITABLE_ROLES:
        existing = e.get_filtered_policy(0, role, slug)
        if existing and not overwrite:
            continue
        for p in existing:
            e.remove_policy(*p)
        for res, acts in defaults[role].items():
            for act in acts:
                e.add_policy(role, slug, res, act)
        for res, act in _DOC_EXTRAS:
            e.add_policy(role, slug, res, act)
        changed = True
    if changed:
        e.save_policy()


def get_workspace_role_matrix(slug: str) -> dict:
    """Return {role: {resource: [actions]}} for the editable roles in a workspace.

    Lazily seeds defaults if the workspace has no policies yet (safety net for
    workspaces created before per-workspace roles existed).
    """
    e = get_enforcer()
    if not any(e.get_filtered_policy(0, role, slug) for role in EDITABLE_ROLES):
        seed_workspace_roles(slug)
    out = {}
    for role in EDITABLE_ROLES:
        pols = e.get_filtered_policy(0, role, slug)
        out[role] = {
            res: [a for a in MATRIX_ACTIONS if any(p[2] == res and p[3] == a for p in pols)]
            for res in MATRIX_RESOURCES
        }
    return out


def set_workspace_role_permissions(slug: str, role: str, perms: dict):
    """Replace the matrix-managed permissions for one editable role in a workspace.

    ``perms`` is {resource: [actions]}. Invariants (ROLE_INVARIANTS) are always
    re-applied so a role can't be stripped of required management rights. Non-matrix
    grants (document review/comment) are left untouched.
    """
    if role not in EDITABLE_ROLES:
        raise ValueError(f"Role '{role}' is not editable")
    e = get_enforcer()
    inv = ROLE_INVARIANTS.get(role, {})
    # Remove only the matrix-managed rows for this role+workspace.
    for p in e.get_filtered_policy(0, role, slug):
        if p[2] in MATRIX_RESOURCES and p[3] in MATRIX_ACTIONS:
            e.remove_policy(*p)
    for res in MATRIX_RESOURCES:
        acts = {a for a in perms.get(res, []) if a in MATRIX_ACTIONS}
        acts |= set(inv.get(res, []))  # force invariants
        for act in acts:
            e.add_policy(role, slug, res, act)
    e.save_policy()


def check_permission(username: str, workspace_slug: str, resource: str, action: str) -> bool:
    """Check if a user has permission."""
    e = get_enforcer()
    return e.enforce(username, workspace_slug, resource, action)


def assign_role(username: str, role: str, workspace_slug: str):
    """Assign a role to a user in a workspace."""
    e = get_enforcer()
    e.add_grouping_policy(username, role, workspace_slug)
    e.save_policy()


def remove_role(username: str, role: str, workspace_slug: str):
    """Remove a role from a user."""
    e = get_enforcer()
    e.remove_grouping_policy(username, role, workspace_slug)
    e.save_policy()


def get_user_roles(username: str, workspace_slug: str) -> list:
    """Get all roles for a user in a workspace."""
    e = get_enforcer()
    # Get all grouping policies and filter for this user + workspace
    all_g = e.get_grouping_policy()
    return [p[1] for p in all_g if p[0] == username and (len(p) < 3 or p[2] == workspace_slug)]


def get_workspace_members(workspace_slug: str) -> list:
    """Get all members and their roles.

    Reloads the policy from the DB adapter first so the list reflects role grants (e.g. a
    freshly-created agent, or a just-added member) made by ANY api worker. The enforcer is a
    per-process in-memory singleton and there's no cross-worker watcher, so without this reload a
    grant persisted by one worker would be invisible to a read served by another until restart —
    which showed up as "created an agent but it doesn't appear in the Team list". Best-effort: if
    the reload fails we fall back to the in-memory policy rather than erroring the members list.
    """
    e = get_enforcer()
    try:
        e.load_policy()
    except Exception:
        pass
    all_g = e.get_grouping_policy()
    return [{"username": p[0], "role": p[1]} for p in all_g if len(p) >= 3 and p[2] == workspace_slug]


def can_manage_members(username: str, workspace_slug: str) -> bool:
    """True if the user may add/remove members or change roles in this workspace.

    Granted to anyone holding the ``members:update`` permission — i.e. owner and
    admin under the default policy set.
    """
    return check_permission(username, workspace_slug, "members", "update")


def require_permission(resource: str, action: str):
    """FastAPI dependency factory that enforces a Casbin permission.

    Usage in a route that lives under ``/workspaces/{slug}/...``::

        @router.delete("/{id}")
        async def delete_thing(
            slug: str, id: str,
            _: None = Depends(require_permission("issues", "delete")),
        ): ...

    The workspace owner always passes. Otherwise the user's Casbin roles in the
    workspace decide. This is what makes "customer cannot delete" real on any
    route that opts in by adding the dependency.
    """
    from fastapi import Depends, HTTPException, Path
    from sqlalchemy.orm import Session
    from ..core.database import get_db
    from ..middleware.auth import get_current_user
    from ..models.user import User
    from ..models.workspace import Workspace

    def _dep(
        slug: str = Path(...),
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
    ):
        ws = db.query(Workspace).filter(Workspace.slug == slug).first()
        if ws and ws.owner_id == current_user.id:
            return  # workspace owner bypasses role checks
        if not check_permission(current_user.username, slug, resource, action):
            raise HTTPException(
                status_code=403,
                detail=f"Your role does not allow {action} on {resource}",
            )

    return _dep


def get_user_workspace_slugs(username: str) -> list:
    """All workspace slugs this user has any role in (membership, regardless of role).

    Used to scope workspace listing/access by membership — not just ownership — so a
    user who auto-joined their domain's workspace as a member (rather than creating it
    as owner) can still see and open it.
    """
    e = get_enforcer()
    all_g = e.get_grouping_policy()
    return list({p[2] for p in all_g if p[0] == username and len(p) >= 3})