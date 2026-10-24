"""Additional agent API keys (api_keys): project scope, expiry, revocation, and the admin
endpoints that mint them. Uses a TestClient with only get_db overridden so the REAL auth +
access dependencies run; workspace roles are stubbed like the other access tests."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.api import members
from app.core import access
from app.core.database import get_db
from app.core.security import create_token_pair, generate_api_key, hash_api_key, api_key_hint
from app.models.api_key import ApiKey
from app.models.repository import Repository, RepositoryVisibility
from app.models.workspace import Workspace


@pytest.fixture()
def api_client(db):
    def _override_get_db():
        yield db
    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture()
def setup(db, owner, agent_user, monkeypatch):
    """A workspace owned by `owner` with two projects; `agent_user` holds the agent role."""
    def roles(username, slug):
        return ["agent"] if username == agent_user.username else []
    monkeypatch.setattr(access, "get_user_roles", roles)
    monkeypatch.setattr(members, "get_user_roles", roles)

    ws = Workspace(name="WS", slug=f"ws-{uuid.uuid4().hex[:8]}", owner_id=owner.id)
    db.add(ws)
    db.flush()
    projects = []
    for _ in range(2):
        r = Repository(owner_id=owner.id, name=f"r_{uuid.uuid4().hex[:8]}", workspace_id=ws.id,
                       visibility=RepositoryVisibility.PRIVATE)
        db.add(r)
        projects.append(r)
    db.flush()
    return ws, projects[0], projects[1]


def _key(db, user, repository=None, **kw):
    key = generate_api_key()
    db.add(ApiKey(user_id=user.id, name="test", key_hash=hash_api_key(key),
                  key_hint=api_key_hint(key), repository_id=repository.id if repository else None, **kw))
    db.flush()
    return key


def _docs(client, owner, project, key):
    return client.get(f"/api/v1/repos/{owner.username}/{project.name}/documents",
                      headers={"X-API-Key": key})


def test_scoped_key_reaches_only_its_project(api_client, db, owner, agent_user, setup):
    _, alpha, beta = setup
    key = _key(db, agent_user, alpha)
    assert _docs(api_client, owner, alpha, key).status_code == 200
    assert _docs(api_client, owner, beta, key).status_code == 403


def test_unscoped_extra_key_reaches_every_project_the_role_allows(api_client, db, owner, agent_user, setup):
    _, alpha, beta = setup
    key = _key(db, agent_user)
    assert _docs(api_client, owner, alpha, key).status_code == 200
    assert _docs(api_client, owner, beta, key).status_code == 200


def test_expired_and_revoked_keys_are_rejected(api_client, db, owner, agent_user, setup):
    _, alpha, _ = setup
    now = datetime.now(timezone.utc)
    assert _docs(api_client, owner, alpha, _key(db, agent_user, alpha, expires_at=now - timedelta(seconds=1))).status_code == 401
    assert _docs(api_client, owner, alpha, _key(db, agent_user, alpha, revoked_at=now)).status_code == 401
    assert _docs(api_client, owner, alpha, _key(db, agent_user, alpha, expires_at=now + timedelta(days=1))).status_code == 200


def test_scoped_key_cannot_mint_an_unscoped_key(api_client, db, owner, agent_user, setup):
    _, alpha, _ = setup
    key = _key(db, agent_user, alpha)
    resp = api_client.post(f"/api/v1/repos/{owner.username}/{alpha.name}/tasks/api-key",
                           headers={"X-API-Key": key})
    assert resp.status_code == 403


def test_scoped_key_narrows_project_listings(db, agent_user, setup):
    _, alpha, beta = setup
    agent_user.api_key_repository_id = alpha.id
    assert access.listable_repo_ids_for_user(db, agent_user) == {alpha.id}
    agent_user.api_key_repository_id = None
    assert {alpha.id, beta.id} <= access.listable_repo_ids_for_user(db, agent_user)


def test_admin_creates_lists_and_revokes_agent_keys(api_client, db, owner, agent_user, setup):
    ws, alpha, _ = setup
    jwt = {"Authorization": f"Bearer {create_token_pair(str(owner.id))['access_token']}"}
    base = f"/api/v1/workspaces/{ws.slug}/members/agents/{agent_user.username}/keys"

    resp = api_client.post(base, json={"name": "alpha worker", "project": f"{owner.username}/{alpha.name}",
                                       "expires_in_days": 7}, headers=jwt)
    assert resp.status_code == 200, resp.text
    created = resp.json()
    assert created["api_key"].startswith("gpc_")
    assert created["project"] == f"{owner.username}/{alpha.name}"
    assert created["expires_at"] is not None

    assert api_client.post(base, json={"name": "x", "project": f"{owner.username}/missing"},
                           headers=jwt).status_code == 404

    listed = api_client.get(base, headers=jwt).json()
    assert [k["id"] for k in listed] == [created["id"]]
    assert "api_key" not in listed[0]

    assert _docs(api_client, owner, alpha, created["api_key"]).status_code == 200
    revoked = api_client.delete(f"{base}/{created['id']}", headers=jwt).json()
    assert revoked["revoked_at"] is not None
    assert _docs(api_client, owner, alpha, created["api_key"]).status_code == 401
