"""Agent keys on the review / milestone / proposal routes that ros MCP tools call.

Uses a TestClient with only get_db overridden, so the REAL API-key auth runs (the shared ``client``
fixture overrides auth, which hid that these routes refused agent keys with 401):

* request_document_review, list_document_reviewers, list_review_queue, create_milestone — agents may
  call them (they're in agent role allowlists / documented as agent-callable);
* submit_document_review, decide_proposal — accountability actions: an agent key gets a clear 403
  "only a human…", not a 401 that reads like a broken key.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.core.security import set_user_api_key
from app.main import app
from app.models.document import Document, DocumentRevision
from app.models.repository import Repository, RepositoryVisibility

KEY = "gpc_agent_review_routes_key"
HDR = {"X-API-Key": KEY}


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
def agent(db, make_user):
    a = make_user(user_type="agent")
    set_user_api_key(a, KEY)
    db.flush()
    return a


@pytest.fixture()
def repo_doc(db, agent):
    repo = Repository(owner_id=agent.id, name=f"r_{uuid.uuid4().hex[:8]}", visibility=RepositoryVisibility.PRIVATE)
    db.add(repo)
    db.flush()
    doc = Document(repository_id=repo.id, title="Spec", author_id=agent.id, readiness="in_review")
    db.add(doc)
    db.flush()
    rev = DocumentRevision(document_id=doc.id, revision_number=1, editor_id=agent.id, title=doc.title,
                           content_json={"type": "doc", "content": []}, content_html="<p>x</p>", content_text="x")
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return repo, doc


def _doc_url(agent, repo, doc, tail):
    return f"/api/v1/repos/{agent.username}/{repo.name}/documents/{doc.id}/{tail}"


def test_agent_routes_a_document_for_review_and_reads_the_state(api_client, agent, make_user, repo_doc):
    repo, doc = repo_doc
    human = make_user()
    r = api_client.post(_doc_url(agent, repo, doc, "request-review"), headers=HDR,
                        json={"reviewer_usernames": [human.username, agent.username]})
    assert r.status_code == 200, r.text
    assert r.json()["reviewers"] == 2

    r = api_client.get(_doc_url(agent, repo, doc, "reviews"), headers=HDR)
    assert r.status_code == 200, r.text

    r = api_client.get("/api/v1/reviews", headers=HDR)          # the agent's own queue
    assert r.status_code == 200, r.text
    assert [x["document_id"] for x in r.json()["reviews"]] == [str(doc.id)]


def test_agent_cannot_decide_a_review(api_client, agent, repo_doc):
    repo, doc = repo_doc
    api_client.post(_doc_url(agent, repo, doc, "request-review"), headers=HDR,
                    json={"reviewer_usernames": [agent.username]})
    r = api_client.post(_doc_url(agent, repo, doc, "reviews"), headers=HDR, json={"status": "approved"})
    assert r.status_code == 403, r.text
    assert "human" in r.json()["detail"]


def test_agent_cannot_decide_a_proposal(api_client, agent):
    r = api_client.post(f"/api/v1/proposals/{uuid.uuid4()}/decide", headers=HDR, json={"decision": "accepted"})
    assert r.status_code == 403, r.text
    assert "human" in r.json()["detail"]


def test_agent_creates_a_milestone(api_client, agent, repo_doc):
    repo, _ = repo_doc
    r = api_client.post(f"/api/v1/repos/{agent.username}/{repo.name}/issues/milestones", headers=HDR,
                        json={"title": "Sprint 1"})
    assert r.status_code == 201, r.text
    assert r.json()["title"] == "Sprint 1"


def test_routes_still_refuse_a_request_with_no_credential(api_client, agent, repo_doc):
    repo, doc = repo_doc
    assert api_client.get("/api/v1/reviews").status_code == 401
    assert api_client.get(_doc_url(agent, repo, doc, "reviews")).status_code == 401
