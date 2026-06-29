"""Repository ↔ workspace assignment: create/attach a project to a workspace so the
whole org (full-access members) can reach it, not just the creator."""

from app.models.workspace import Workspace
from app.models.repository import Repository


def _uniq(p):
    import uuid as _u
    return f"{p}{_u.uuid4().hex[:8]}"


def test_create_repo_in_owned_workspace(client, db, owner, support_ws):
    """Owner of the workspace can create a project directly inside it."""
    resp = client.post("/api/v1/repos", json={
        "name": _uniq("proj-"),
        "workspace_id": str(support_ws.id),
    })
    assert resp.status_code == 201, resp.text
    assert resp.json()["workspace_id"] == str(support_ws.id)


def test_create_repo_without_workspace_is_personal(client):
    """Omitting workspace_id yields an owner-only project (workspace_id null)."""
    resp = client.post("/api/v1/repos", json={"name": _uniq("solo-")})
    assert resp.status_code == 201, resp.text
    assert resp.json()["workspace_id"] is None


def test_create_repo_in_foreign_workspace_forbidden(client, db, make_user):
    """A workspace the caller has no full-access role in can't be targeted."""
    other = make_user(user_type="human")
    ws = Workspace(name=_uniq("Other "), slug=_uniq("other-"), owner_id=other.id)
    db.add(ws)
    db.flush()
    resp = client.post("/api/v1/repos", json={
        "name": _uniq("proj-"),
        "workspace_id": str(ws.id),
    })
    assert resp.status_code == 403, resp.text


def test_attach_existing_repo_to_workspace(client, db, owner, repo, support_ws):
    """PATCH can move an existing owner-only repo into a workspace the owner administers."""
    assert repo.workspace_id is None
    resp = client.patch(
        f"/api/v1/repos/{owner.username}/{repo.name}",
        json={"workspace_id": str(support_ws.id)},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["workspace_id"] == str(support_ws.id)
    db.refresh(repo)
    assert repo.workspace_id == support_ws.id
