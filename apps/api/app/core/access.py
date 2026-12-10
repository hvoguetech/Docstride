"""Shared repository (project) access control.

Workspace membership grants project access — being a member of a workspace means you can reach its
projects, no per-project grant needed. Roles differ only in what MORE they can do:

* Project-access roles — owner / admin / agent / user (internal members) — reach every repository
  ("project") in their workspace.
* Confined role — customer (external support clients) — can only reach a project they own or one an
  admin has explicitly granted them via the ``repository_members`` table. Support clients must not
  see the whole workspace, so they stay per-project.

All repo/project/issue/document access funnels through ``ensure_repo_access``,
so the confinement is enforced in one place. List endpoints use
``accessible_repo_ids`` to hide projects a confined user can't open.
"""

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..models.workspace import Workspace
from ..models.repository import Repository, RepositoryMember
from ..models.team import Team, TeamMember
from ..rbac.enforcer import get_user_roles
from ..rbac import fga

# Roles that may place/own projects & administer the workspace (the stronger tier — gates attaching
# a project to a workspace via ``ensure_workspace_full_access``).
FULL_ACCESS_ROLES = {"owner", "admin", "agent"}
# Roles that can REACH every project in their workspace (membership ⇒ project access). Adds the
# internal member role ``user`` to the full-access set — a member sees all projects with no per-repo
# grant. ``customer`` (external support client) is intentionally excluded and stays confined.
PROJECT_ACCESS_ROLES = FULL_ACCESS_ROLES | {"user"}
# Roles confined to projects they own or were explicitly assigned to.
CONFINED_ROLES = {"customer"}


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


def _has_project_access(roles) -> bool:
    """True if any role reaches every project in the workspace (owner/admin/agent/user).
    ``customer`` is excluded — support clients stay confined to assigned projects."""
    return any(r in PROJECT_ACCESS_ROLES for r in roles)


def _team_granted_roles(db: Session, user, workspace_id) -> list:
    """Roles conferred on this user by teams they belong to in the workspace (teams as an access
    unit). A team with ``granted_role`` set treats its members as holding that role for project
    access. Best-effort — never raises."""
    try:
        rows = (
            db.query(Team.granted_role)
            .join(TeamMember, TeamMember.team_id == Team.id)
            .filter(
                Team.workspace_id == workspace_id,
                Team.granted_role.isnot(None),
                TeamMember.user_id == user.id,
            )
            .all()
        )
        return [r for (r,) in rows if r]
    except Exception:  # pragma: no cover - the teams table/column may be mid-migration
        return []


def workspace_roles(db: Session, user, workspace) -> list:
    """A user's effective workspace roles for ACCESS decisions: their own Casbin role(s) PLUS any
    role a team they belong to confers. This is what the project-access gate + list helpers resolve,
    so adding someone to a team with a granted role grants them that team's project access."""
    try:
        roles = list(get_user_roles(user.username, workspace.slug) or [])
    except Exception:
        roles = []
    roles.extend(_team_granted_roles(db, user, workspace.id))
    return roles


def ensure_workspace_full_access(db: Session, workspace_id, current_user) -> Workspace:
    """Raise unless the user may place/own projects in this workspace — i.e. they own
    the workspace or hold a full-access role (owner/admin/agent) in it. Returns the
    Workspace. Used to gate attaching a repository to a workspace so it becomes visible
    to the whole org (every full-access member), not just the repo's creator."""
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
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


def _agent_creator(db: Session, user):
    """The person who created this agent account — its authority ceiling (atlas #392) — or None for
    humans and for legacy agents with no recorded creator (unchanged behaviour)."""
    from .actors import is_agent_account
    if user is None or not is_agent_account(user) or not getattr(user, "created_by_id", None):
        return None
    if user.created_by_id == user.id:
        return None
    from ..models.user import User
    return db.get(User, user.created_by_id)


def ensure_repo_access(repository, current_user, db: Session) -> None:
    """Raise 403 unless the user may access this repository (project). For an agent account the
    delegation ceiling also applies: the person who created it must be able to access the project too
    — an agent can never reach more than its creator (agent-readiness M3.2)."""
    _ensure_repo_access_one(repository, current_user, db)
    creator, seen = _agent_creator(db, current_user), {current_user.id}
    while creator is not None and creator.id not in seen:
        seen.add(creator.id)
        try:
            _ensure_repo_access_one(repository, creator, db)
        except HTTPException:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=(
                "Access denied — this agent can only reach projects its creator "
                f"({creator.username}) can access"))
        creator = _agent_creator(db, creator)


def _ensure_repo_access_one(repository, current_user, db: Session) -> None:
    """Raise 403 unless this one principal may access the repository (project).

    Allowed when the user:
      * owns the repo, or
      * is a workspace member with a project-access role (owner/admin/agent/user), or
      * is a confined member (customer) with an explicit grant for it.
    """
    if repository is None:
        return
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

    roles = workspace_roles(db, current_user, ws)

    if not roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    # Members (owner/admin/agent/user, incl. via a team's granted role) reach every project.
    if _has_project_access(roles):
        return

    # Confined roles (customer) need an explicit per-project grant.
    if is_repo_member(db, repository.id, current_user.id):
        return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Your role is limited to projects assigned to you",
    )


def _accessible_repo_ids_one(db: Session, workspace, current_user):
    """Repo ids in ``workspace`` the user may see, or ``None`` meaning "all".

    Use in list endpoints to scope cross-repo results. Returning ``None`` lets
    callers skip filtering entirely for full-access users.
    """
    if workspace.owner_id == current_user.id:
        return None
    if fga.enabled():
        u = fga.user_ref(current_user.username)
        if fga.check(u, "full_access", fga.ws(workspace.slug)):
            return None  # sees every repo in the workspace
        allowed = set(fga.list_objects(u, "reader", "repository"))
        rows = db.query(Repository.id).filter(Repository.workspace_id == workspace.id).all()
        return [rid for (rid,) in rows if str(rid) in allowed]
    roles = workspace_roles(db, current_user, workspace)
    if _has_project_access(roles):
        return None

    # Confined (customer): projects they own in this workspace + explicit grants.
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


def _accessible_repo_ids_for_user_one(db: Session, user) -> set:
    """All repository ids the user may see across EVERY workspace — ROLE-AWARE (mirrors
    ``ensure_repo_access``): repos they own + explicit per-project grants, plus every repo in a
    workspace where they own it or hold a project-access role (owner/admin/agent/user). A ``customer``
    (confined) gets only owned + assigned — support clients don't see the whole workspace."""
    if fga.enabled():
        allowed = set(fga.list_objects(fga.user_ref(user.username), "reader", "repository"))
        return {rid for (rid,) in db.query(Repository.id).all() if str(rid) in allowed}
    ids = {
        rid for (rid,) in db.query(Repository.id).filter(Repository.owner_id == user.id).all()
    }
    ids.update(
        rm.repository_id
        for rm in db.query(RepositoryMember.repository_id).filter(RepositoryMember.user_id == user.id).all()
    )
    for ws in db.query(Workspace).all():
        roles = workspace_roles(db, user, ws)
        if ws.owner_id == user.id or _has_project_access(roles):
            ids.update(
                rid for (rid,) in
                db.query(Repository.id).filter(Repository.workspace_id == ws.id).all()
            )
    return ids


def _listable_repo_ids_for_user_one(db: Session, user) -> set:
    """Repo ids the user should SEE in the projects list across all workspaces — ROLE-AWARE, so
    the list never shows a project they'd be 403'd from opening (mirrors ensure_repo_access):

      * repos they own (anywhere) + explicit per-project grants (repository_members), plus
      * every repo in a workspace where they own it or hold a PROJECT-ACCESS role (owner/admin/agent/user).

    The confined role (customer) does NOT get the whole workspace — only owned + assigned. This is
    what /repos should filter on; the owner-OR-member-only filter it used before hid projects from
    workspace members who own no repo and have no explicit grant."""
    if fga.enabled():
        allowed = set(fga.list_objects(fga.user_ref(user.username), "reader", "repository"))
        return {rid for (rid,) in db.query(Repository.id).all() if str(rid) in allowed}
    ids = {rid for (rid,) in db.query(Repository.id).filter(Repository.owner_id == user.id).all()}
    ids.update(
        rm.repository_id
        for rm in db.query(RepositoryMember.repository_id).filter(RepositoryMember.user_id == user.id).all()
    )
    for ws in db.query(Workspace).all():
        roles = workspace_roles(db, user, ws)
        if ws.owner_id == user.id or _has_project_access(roles):
            ids.update(
                rid for (rid,) in
                db.query(Repository.id).filter(Repository.workspace_id == ws.id).all()
            )
    return ids


# ── delegation ceiling for the listing helpers (agent-readiness M3.2) ───────────────────────────────
# An agent account sees only what it AND its creator can see, so lists never show a project the
# agent would be refused (ensure_repo_access applies the same ceiling).


def _ceiling_chain(db: Session, user):
    out, seen, c = [], {getattr(user, "id", None)}, _agent_creator(db, user)
    while c is not None and c.id not in seen:
        out.append(c)
        seen.add(c.id)
        c = _agent_creator(db, c)
    return out


def accessible_repo_ids(db: Session, workspace, current_user):
    """Repo ids in ``workspace`` the user may see, or ``None`` meaning "all" (see the _one variant)."""
    ids = _accessible_repo_ids_one(db, workspace, current_user)
    for creator in _ceiling_chain(db, current_user):
        cids = _accessible_repo_ids_one(db, workspace, creator)
        if cids is None:
            continue
        ids = list(cids) if ids is None else [r for r in ids if r in set(cids)]
    return ids


def accessible_repo_ids_for_user(db: Session, user) -> set:
    ids = _accessible_repo_ids_for_user_one(db, user)
    for creator in _ceiling_chain(db, user):
        ids &= _accessible_repo_ids_for_user_one(db, creator)
    return ids


def listable_repo_ids_for_user(db: Session, user) -> set:
    ids = _listable_repo_ids_for_user_one(db, user)
    for creator in _ceiling_chain(db, user):
        ids &= _listable_repo_ids_for_user_one(db, creator)
    return ids


def can_place_projects(db: Session, ws: Workspace, current_user) -> bool:
    """Whether the user may put projects in this workspace (``ensure_workspace_full_access`` without raising):
    the New project dialog and "Move to workspace" offer only these workspaces."""
    try:
        ensure_workspace_full_access(db, ws.id, current_user)
        return True
    except HTTPException:
        return False
