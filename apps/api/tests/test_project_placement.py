"""Where a project lives: in a workspace (everyone in it can open it) or personal (only its owner).

The New project dialog and "Move to workspace" offer only workspaces you may add projects to — the
``can_add_projects`` flag on GET /workspaces (owner / admin / agent). A personal project moved into a
workspace gets the workspace's people as members (assignees, subscribers).

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations


def _ws_flags(client):
    r = client.get("/api/v1/workspaces")
    assert r.status_code == 200, r.text
    return {w["id"]: w["can_add_projects"] for w in r.json()["workspaces"]}


def test_owner_can_add_projects(client, support_ws):
    assert _ws_flags(client)[str(support_ws.id)] is True


def test_user_role_cannot_add_projects(client, support_ws, make_user, monkeypatch):
    import app.api.workspaces as wsapi
    import app.core.access as access
    member = make_user()
    monkeypatch.setattr(wsapi, "get_user_workspace_slugs", lambda username: [support_ws.slug])
    monkeypatch.setattr(access, "get_user_roles", lambda username, slug: ["user"] if username == member.username else [])
    client.set_user(member)
    assert _ws_flags(client)[str(support_ws.id)] is False
    monkeypatch.setattr(access, "get_user_roles", lambda username, slug: ["admin"] if username == member.username else [])
    assert _ws_flags(client)[str(support_ws.id)] is True


def test_moving_a_personal_project_into_the_workspace(client, db, repo, owner, support_ws, make_user, monkeypatch):
    import app.api.repositories as repos
    teammate = make_user()
    monkeypatch.setattr(repos, "get_workspace_members", lambda slug: [{"username": teammate.username}])
    base = f"/api/v1/repos/{owner.username}/{repo.name}"
    assert repo.workspace_id is None
    before = {m["username"] for m in client.get(f"{base}/members").json()}
    assert teammate.username not in before
    r = client.patch(base, json={"workspace_id": str(support_ws.id)})
    assert r.status_code == 200, r.text
    assert r.json()["workspace_id"] == str(support_ws.id)
    after = {m["username"] for m in client.get(f"{base}/members").json()}
    assert teammate.username in after


def test_creating_a_project_in_the_workspace(client, support_ws):
    r = client.post("/api/v1/repos", json={"name": "placed-project", "workspace_id": str(support_ws.id)})
    assert r.status_code in (200, 201), r.text
    assert r.json()["workspace_id"] == str(support_ws.id)
