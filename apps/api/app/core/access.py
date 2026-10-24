"""Shared repository (project) access control.

Two tiers of workspace role:

* Full-access roles — owner / admin / agent — can reach every repository
  ("project") in their workspace.
* Confined roles — user / customer — can only reach a project they own or one an
  admin has explicitly granted them via the ``repository_members`` table.

All repo/project/issue/document access funnels through ``ensure_repo_access``,
so the confinement is enforced in one place. List endpoints use
``accessible_repo_ids`` to hide projects a confined user can't open.

A request authenticated with a project-scoped API key (see ``models/api_key.py``) carries
``current_user.api_key_repository_id``; every helper here narrows to that one project on top
of the role checks — a key scope can only restrict, never grant.
"""

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..models.workspace import Workspace
from ..models.repository import Repository, RepositoryMember
from ..rbac.enforcer import get_user_roles
from ..rbac import fga

# Roles that see every project in a workspace.
FULL_ACCESS_ROLES = {"owner", "admin", "agent"}
# Roles confined to projects they own or were assigned to.
CONFINED_ROLES = {"user", "customer"}


def is_repo_member(db: Session, repository_id, user_id) -> bool:
    """True if the user has an explicit per-project access grant."""
    return (
        db.query(RepositoryMember)
        .filter(
            RepositoryMember.repository_id == repository_id,
            RepositoryMember.user_id == user_id,
        )
        .first()
        is not None
    )


def _has_full_access(roles) -> bool:
    return any(r in FULL_ACCESS_ROLES for r in roles)


def key_scope(user):
    """The project id a scoped API key limits this request to, or ``None`` (unscoped)."""
    return getattr(user, "api_key_repository_id", None)


def _narrow(ids, user):
    """Intersect a repo-id collection with the caller's key scope (no-op when unscoped)."""
    scope = key_scope(user)
    if scope is None:
        return ids
    return type(ids)(rid for rid in ids if rid == scope)


def ensure_workspace_full_access(db: Session, workspace_id, current_user) -> Workspace:
    """Raise unless the user may place/own projects in this workspace — i.e. they own
    the workspace or hold a full-access role (owner/admin/agent) in it. Returns the
    Workspace. Used to gate attaching a repository to a workspace so it becomes visible
    to the whole org (every full-access member), not just the repo's creator."""
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if key_scope(current_user) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A project-scoped API key cannot act on the workspace",
        )
    if ws.owner_id == current_user.id:
        return ws
    if fga.enabled():
        if fga.check(fga.user_ref(current_user.username), "full_access", fga.ws(ws.slug)):
            return ws
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You need an owner/admin/agent role in this workspace to put a project in it",
        )
    try:
        roles = get_user_roles(current_user.username, ws.slug) or []
    except Exception:
        roles = []
    if not _has_full_access(roles):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You need an owner/admin/agent role in this workspace to put a project in it",
        )
    return ws


def ensure_repo_access(repository, current_user, db: Session) -> None:
    """Raise 403 unless the user may access this repository (project).

    Allowed when the user:
      * owns the repo, or
      * holds a full-access role (owner/admin/agent) in its workspace, or
      * is a confined member (user/customer) with an explicit grant for it.
    """
    if repository is None:
        return
    scope = key_scope(current_user)
    if scope is not None and repository.id != scope:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="This API key is scoped to a different project")
    if repository.owner_id == current_user.id:
        return

    if fga.enabled():
        # reader = owner | confined_member | full_access-from-workspace (see model.fga).
        if fga.check(fga.user_ref(current_user.username), "reader", fga.repo(repository.id)):
            return
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    workspace_id = getattr(repository, "workspace_id", None)
    if not workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if ws is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    try:
        roles = get_user_roles(current_user.username, ws.slug) or []
    except Exception:
        roles = []

    if not roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    # Full-access roles see every project in the workspace.
    if _has_full_access(roles):
        return

    # Confined roles need an explicit per-project grant.
    if is_repo_member(db, repository.id, current_user.id):
        return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Your role is limited to projects assigned to you",
    )


def accessible_repo_ids(db: Session, workspace, current_user):
    """Repo ids in ``workspace`` the user may see, or ``None`` meaning "all".

    Use in list endpoints to scope cross-repo results. Returning ``None`` lets
    callers skip filtering entirely for full-access users.
    """
    ids = _accessible_repo_ids(db, workspace, current_user)
    scope = key_scope(current_user)
    if scope is None:
        return ids
    if ids is None:
        in_ws = db.query(Repository.id).filter(
            Repository.id == scope, Repository.workspace_id == workspace.id).first()
        return [scope] if in_ws else []
    return _narrow(list(ids), current_user)


def _accessible_repo_ids(db: Session, workspace, current_user):
    if workspace.owner_id == current_user.id:
        return None
    if fga.enabled():
        u = fga.user_ref(current_user.username)
        if fga.check(u, "full_access", fga.ws(workspace.slug)):
            return None  # sees every repo in the workspace
        allowed = set(fga.list_objects(u, "reader", "repository"))
        rows = db.query(Repository.id).filter(Repository.workspace_id == workspace.id).all()
        return [rid for (rid,) in rows if str(rid) in allowed]
    try:
        roles = get_user_roles(current_user.username, workspace.slug) or []
    except Exception:
        roles = []
    if _has_full_access(roles):
        return None

    # Confined: projects they own in this workspace + explicit grants.
    owned = {
        r.id
        for r in db.query(Repository.id)
        .filter(
            Repository.workspace_id == workspace.id,
            Repository.owner_id == current_user.id,
        )
        .all()
    }
    assigned = {
        rm.repository_id
        for rm in db.query(RepositoryMember.repository_id)
        .join(Repository, Repository.id == RepositoryMember.repository_id)
        .filter(
            Repository.workspace_id == workspace.id,
            RepositoryMember.user_id == current_user.id,
        )
        .all()
    }
    return list(owned | assigned)


def accessible_repo_ids_for_user(db: Session, user) -> set:
    """See ``_accessible_repo_ids_for_user``; narrowed to the caller's key scope."""
    return _narrow(_accessible_repo_ids_for_user(db, user), user)


def _accessible_repo_ids_for_user(db: Session, user) -> set:
    """All repository ids the user may see across EVERY workspace — repos they own plus
    repos in any workspace they hold a role in. User-global (not per-workspace); use for
    cross-workspace list/feed endpoints (mirrors fleet._accessible_repo_ids)."""
    if fga.enabled():
        allowed = set(fga.list_objects(fga.user_ref(user.username), "reader", "repository"))
        return {rid for (rid,) in db.query(Repository.id).all() if str(rid) in allowed}
    ids = {
        rid for (rid,) in db.query(Repository.id).filter(Repository.owner_id == user.id).all()
    }
    for ws in db.query(Workspace).all():
        try:
            if get_user_roles(user.username, ws.slug):
                ids.update(
                    rid for (rid,) in
                    db.query(Repository.id).filter(Repository.workspace_id == ws.id).all()
                )
        except Exception:  # pragma: no cover - RBAC lookup is best-effort
            pass
    return ids


def listable_repo_ids_for_user(db: Session, user) -> set:
    """See ``_listable_repo_ids_for_user``; narrowed to the caller's key scope."""
    return _narrow(_listable_repo_ids_for_user(db, user), user)


def _listable_repo_ids_for_user(db: Session, user) -> set:
    """Repo ids the user should SEE in the projects list across all workspaces — ROLE-AWARE, so
    the list never shows a project they'd be 403'd from opening (mirrors ensure_repo_access):

      * repos they own (anywhere) + explicit per-project grants (repository_members), plus
      * every repo in a workspace where they own it or hold a FULL-ACCESS role (owner/admin/agent).

    Confined roles (user/customer) do NOT get the whole workspace — only owned + assigned. This is
    what /repos should filter on; the owner-OR-member-only filter it used before hid projects from
    workspace admins/agents who own no repo and have no explicit grant."""
    if fga.enabled():
        allowed = set(fga.list_objects(fga.user_ref(user.username), "reader", "repository"))
        return {rid for (rid,) in db.query(Repository.id).all() if str(rid) in allowed}
    ids = {rid for (rid,) in db.query(Repository.id).filter(Repository.owner_id == user.id).all()}
    ids.update(
        rm.repository_id
        for rm in db.query(RepositoryMember.repository_id).filter(RepositoryMember.user_id == user.id).all()
    )
    for ws in db.query(Workspace).all():
        try:
            roles = get_user_roles(user.username, ws.slug) or []
        except Exception:  # pragma: no cover - RBAC lookup is best-effort
            roles = []
        if ws.owner_id == user.id or _has_full_access(roles):
            ids.update(
                rid for (rid,) in
                db.query(Repository.id).filter(Repository.workspace_id == ws.id).all()
            )
    return ids
