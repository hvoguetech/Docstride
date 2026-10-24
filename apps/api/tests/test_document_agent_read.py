"""Agents (gpc_ API key) can READ linked documents in full, with repo-access still
enforced. Uses a TestClient with only get_db overridden so the REAL auth + access
dependencies run (the shared `client` fixture overrides auth, which would mask this)."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.security import set_user_api_key
from app.core.database import get_db
from app.models.repository import Repository, RepositoryVisibility
from app.models.document import Document, DocumentRevision


@pytest.fixture()
def api_client(db):
    def _override_get_db():
        yield db
    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _repo_owned_by(db, user, name=None):
    r = Repository(owner_id=user.id, name=name or f"r_{uuid.uuid4().hex[:8]}",
                   visibility=RepositoryVisibility.PRIVATE)
    db.add(r)
    db.flush()
    return r


def _doc_with_content(db, repo, author, text):
    doc = Document(repository_id=repo.id, title="Linked PRD", author_id=author.id, readiness="draft")
    db.add(doc)
    db.flush()
    rev = DocumentRevision(document_id=doc.id, revision_number=1, editor_id=author.id,
                           title=doc.title, content_json={"type": "doc", "content": []},
                           content_html="<p>x</p>", content_text=text)
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return doc


def test_agent_api_key_can_read_full_document(api_client, db, make_user):
    agent = make_user(user_type="agent")
    set_user_api_key(agent, "gpc_doc_read_test_key")
    db.flush()
    repo = _repo_owned_by(db, agent)  # agent owns it → repo access granted
    doc = _doc_with_content(db, repo, agent, "FULL SPEC BODY: the widget must foo the bar.")

    resp = api_client.get(
        f"/api/v1/repos/{agent.username}/{repo.name}/documents/{doc.id}",
        headers={"X-API-Key": "gpc_doc_read_test_key"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["current_revision"]["content_text"] == "FULL SPEC BODY: the widget must foo the bar."


def test_document_read_requires_auth(api_client, db, make_user):
    agent = make_user(user_type="agent")
    set_user_api_key(agent, "gpc_doc_read_test_key2")
    db.flush()
    repo = _repo_owned_by(db, agent)
    doc = _doc_with_content(db, repo, agent, "body")

    resp = api_client.get(f"/api/v1/repos/{agent.username}/{repo.name}/documents/{doc.id}")
    assert resp.status_code == 401  # no JWT, no API key


def test_agent_cannot_read_document_in_inaccessible_repo(api_client, db, make_user):
    # Agent with a key, but the repo belongs to someone else (no workspace/role).
    other = make_user(user_type="human")
    agent = make_user(user_type="agent")
    set_user_api_key(agent, "gpc_doc_read_test_key3")
    db.flush()
    foreign_repo = _repo_owned_by(db, other)
    doc = _doc_with_content(db, foreign_repo, other, "secret body")

    resp = api_client.get(
        f"/api/v1/repos/{other.username}/{foreign_repo.name}/documents/{doc.id}",
        headers={"X-API-Key": "gpc_doc_read_test_key3"},
    )
    assert resp.status_code == 403  # access still enforced


def test_agent_api_key_can_list_documents(api_client, db, make_user):
    agent = make_user(user_type="agent")
    set_user_api_key(agent, "gpc_doc_read_test_key4")
    db.flush()
    repo = _repo_owned_by(db, agent)
    _doc_with_content(db, repo, agent, "body one")

    resp = api_client.get(
        f"/api/v1/repos/{agent.username}/{repo.name}/documents",
        headers={"X-API-Key": "gpc_doc_read_test_key4"},
    )
    assert resp.status_code == 200, resp.text
    assert any(d["title"] == "Linked PRD" for d in resp.json()["documents"])
