"""Role-aware project-list visibility (`listable_repo_ids_for_user`).

Regression guard for the bug where a workspace admin/agent who owns no repo and
has no explicit per-project grant saw ZERO projects in `/repos` — the list filtered
on `owner OR RepositoryMember` only, ignoring workspace full-access roles. The list
must mirror `ensure_repo_access`: full-access roles see every project in the
workspace; confined roles (user/customer) see only owned + assigned.

Casbin's enforcer writes through its OWN DATABASE_URL connection (not the test's
rolled-back session), so we monkeypatch the single RBAC boundary — `get_user_roles`
— rather than seed grouping policies (which would leak past the sandbox).
"""

import uuid

import app.core.access as access
from app.core.access import listable_repo_ids_for_user
from app.models.repository import Repository, RepositoryMember, RepositoryVisibility
from app.models.workspace import Workspace


def _uniq(p):
    return f"{p}{uuid.uuid4().hex[:8]}"


def _repo(db, owner_id, workspace_id=None):
    r = Repository(
        owner_id=owner_id,
        name=_uniq("repo_"),
        visibility=RepositoryVisibility.PRIVATE,
        workspace_id=workspace_id,
    )
    db.add(r)
    db.flush()
    return r


def _patch_roles(monkeypatch, mapping):
    """Route get_user_roles(username, slug) → mapping[slug] (default [])."""
    monkeypatch.setattr(
        access, "get_user_roles", lambda username, slug: list(mapping.get(slug, []))
    )


def test_workspace_admin_without_owned_repo_sees_workspace_projects(db, make_user, monkeypatch):
    """The anchit case: a workspace admin who owns no repo + no explicit grant still
    sees every project in that workspace."""
    admin = make_user(user_type="human")
    wsowner = make_user(user_type="human")
    ws = Workspace(name=_uniq("WS "), slug=_uniq("ws-"), owner_id=wsowner.id)
    db.add(ws)
    db.flush()
    r1 = _repo(db, wsowner.id, ws.id)
    r2 = _repo(db, wsowner.id, ws.id)
    personal = _repo(db, admin.id)  # owned-anywhere is always visible

    _patch_roles(monkeypatch, {ws.slug: ["admin"]})
    visible = listable_repo_ids_for_user(db, admin)

    assert r1.id in visible
    assert r2.id in visible
    assert personal.id in visible


def test_confined_role_does_not_see_whole_workspace(db, make_user, monkeypatch):
    """The confined role (customer) sees only owned + explicitly-assigned projects — NOT every
    project in the workspace. (`user` is a project-access role: core/access.py PROJECT_ACCESS_ROLES.)"""
    member = make_user(user_type="human")
    wsowner = make_user(user_type="human")
    ws = Workspace(name=_uniq("WS "), slug=_uniq("ws-"), owner_id=wsowner.id)
    db.add(ws)
    db.flush()
    ungranted = _repo(db, wsowner.id, ws.id)
    granted = _repo(db, wsowner.id, ws.id)
    db.add(RepositoryMember(repository_id=granted.id, user_id=member.id))
    db.flush()

    _patch_roles(monkeypatch, {ws.slug: ["customer"]})
    visible = listable_repo_ids_for_user(db, member)

    assert granted.id in visible          # explicit per-project grant
    assert ungranted.id not in visible    # NOT the rest of the workspace


def test_workspace_owner_sees_all_workspace_projects(db, make_user, monkeypatch):
    """Owning the workspace (even with no casbin role rows) grants full visibility."""
    wsowner = make_user(user_type="human")
    ws = Workspace(name=_uniq("WS "), slug=_uniq("ws-"), owner_id=wsowner.id)
    db.add(ws)
    db.flush()
    r1 = _repo(db, wsowner.id, ws.id)

    _patch_roles(monkeypatch, {})  # no roles anywhere
    visible = listable_repo_ids_for_user(db, wsowner)

    assert r1.id in visible
