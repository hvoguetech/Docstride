"""Agent API keys (gpc_…) are stored as a SHA-256 digest + display hint, never in plaintext.
Uses a TestClient with only get_db overridden so the REAL API-key auth dependency runs."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.database import get_db
from app.core.security import generate_api_key, hash_api_key, set_user_api_key
from app.models.repository import Repository, RepositoryVisibility


@pytest.fixture()
def api_client(db):
    def _override_get_db():
        yield db
    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _owned_repo(db, user):
    r = Repository(owner_id=user.id, name=f"r_{uuid.uuid4().hex[:8]}",
                   visibility=RepositoryVisibility.PRIVATE)
    db.add(r)
    db.flush()
    return r


def test_set_user_api_key_stores_digest_and_hint(db, make_user):
    user = make_user(user_type="agent")
    key = generate_api_key()
    set_user_api_key(user, key)
    db.flush()

    assert user.api_key == hash_api_key(key)
    assert key not in user.api_key
    assert user.api_key_hint == f"gpc_…{key[-4:]}"

    set_user_api_key(user, None)
    assert user.api_key is None and user.api_key_hint is None


@pytest.mark.parametrize("as_bearer", [False, True])
def test_presented_key_authenticates_via_digest(api_client, db, make_user, as_bearer):
    agent = make_user(user_type="agent")
    key = generate_api_key()
    set_user_api_key(agent, key)
    db.flush()
    repo = _owned_repo(db, agent)

    headers = {"Authorization": f"Bearer {key}"} if as_bearer else {"X-API-Key": key}
    resp = api_client.get(f"/api/v1/repos/{agent.username}/{repo.name}/documents", headers=headers)
    assert resp.status_code == 200, resp.text


def test_stored_digest_is_not_a_usable_key(api_client, db, make_user):
    agent = make_user(user_type="agent")
    set_user_api_key(agent, generate_api_key())
    db.flush()
    repo = _owned_repo(db, agent)

    # Someone who reads the users table must not be able to replay what is stored there.
    resp = api_client.get(f"/api/v1/repos/{agent.username}/{repo.name}/documents",
                          headers={"X-API-Key": agent.api_key})
    assert resp.status_code == 401
