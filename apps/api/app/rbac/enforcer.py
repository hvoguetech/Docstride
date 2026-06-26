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


def _setup_default_policies(e):
    """Set up default role permissions.

    Team-facing roles are admin / user / customer:
      - admin:    full management — all content actions, plus member management
                  and workspace settings.
      - user:     create / edit / DELETE content.
      - customer: create / edit content, but may NOT delete anything.

    owner and agent are structural (non-team) roles kept intact: owner is the
    workspace creator (full access), agent is the permission set for AI actors.
    Keep this in sync with sql/manual/2026-07-07_replace_roles_with_team_roles.sql
    so fresh and already-deployed databases converge on the same policy set.
    """

    # Owner — everything (workspace creator)
    e.add_policy("owner", "*", "*", "*")

    # Admin — full management of content + members + workspace settings
    for obj in CONTENT_OBJECTS:
        e.add_policy("admin", "*", obj, "*")
    e.add_policy("admin", "*", "workspace", "read")
    e.add_policy("admin", "*", "workspace", "update")
    e.add_policy("admin", "*", "members", "*")

    # User — create / edit / delete content
    for obj in CONTENT_OBJECTS:
        for act in ["read", "create", "update", "delete"]:
            e.add_policy("user", "*", obj, act)
    e.add_policy("user", "*", "documents", "review")
    e.add_policy("user", "*", "documents", "comment")
    e.add_policy("user", "*", "workspace", "read")
    e.add_policy("user", "*", "members", "read")

    # Customer — create / edit content, but NO delete on anything
    for obj in CONTENT_OBJECTS:
        for act in ["read", "create", "update"]:
            e.add_policy("customer", "*", obj, act)
    e.add_policy("customer", "*", "documents", "review")
    e.add_policy("customer", "*", "documents", "comment")
    e.add_policy("customer", "*", "workspace", "read")
    e.add_policy("customer", "*", "members", "read")

    # Agent — read + update issues/sections/docs, create comments
    for obj in ["issues", "documents", "sections"]:
        for act in ["read", "update"]:
            e.add_policy("agent", "*", obj, act)
    e.add_policy("agent", "*", "comments", "read")
    e.add_policy("agent", "*", "comments", "create")
    for obj in ["groups", "releases", "milestones", "labels", "workspace"]:
        e.add_policy("agent", "*", obj, "read")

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
    """Get all members and their roles."""
    e = get_enforcer()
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