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


def _setup_default_policies(e):
    """Set up default role permissions."""

    # Owner — everything
    e.add_policy("owner", "*", "*", "*")

    # Admin — everything except workspace delete
    for obj in ["issues", "documents", "groups", "releases", "milestones", "labels",
                 "projects", "automations", "gates", "folders", "comments", "sections"]:
        e.add_policy("admin", "*", obj, "*")
    e.add_policy("admin", "*", "workspace", "read")
    e.add_policy("admin", "*", "workspace", "update")
    e.add_policy("admin", "*", "members", "read")
    e.add_policy("admin", "*", "members", "update")

    # Member — create/edit issues and docs, read everything else
    for obj in ["issues", "comments", "documents", "sections"]:
        for act in ["read", "create", "update"]:
            e.add_policy("member", "*", obj, act)
    for obj in ["groups", "releases", "milestones", "labels", "projects", "folders"]:
        e.add_policy("member", "*", obj, "read")
    e.add_policy("member", "*", "documents", "review")
    e.add_policy("member", "*", "documents", "comment")
    e.add_policy("member", "*", "workspace", "read")
    e.add_policy("member", "*", "members", "read")

    # Viewer — read only
    for obj in ["issues", "documents", "groups", "releases", "milestones", "labels",
                 "projects", "folders", "comments", "sections", "workspace", "members"]:
        e.add_policy("viewer", "*", obj, "read")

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


def get_user_workspace_slugs(username: str) -> list:
    """All workspace slugs this user has any role in (membership, regardless of role).

    Used to scope workspace listing/access by membership — not just ownership — so a
    user who auto-joined their domain's workspace as a member (rather than creating it
    as owner) can still see and open it.
    """
    e = get_enforcer()
    all_g = e.get_grouping_policy()
    return list({p[2] for p in all_g if p[0] == username and len(p) >= 3})