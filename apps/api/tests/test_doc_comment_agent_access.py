"""Agents work a document's comment threads with their API key (ros MCP list_document_comments /
add_document_comment / resolve_document_comment).

Open threads on the current version block approval, so the agent that writes a doc must be able to read
them, reply and resolve. Uses a TestClient with only get_db overridden so the REAL API-key auth runs
(the shared `client` fixture overrides auth, which would hide a route that refuses API keys)."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.core.security import set_user_api_key
from app.main import app
from app.models.document import Document, DocumentComment, DocumentRevision
from app.models.repository import Repository, RepositoryVisibility
from app.services.comment_threads import open_thread_count

KEY = "gpc_doc_comment_agent_key"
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


def _doc(db, author, *, repo=None, workspace=None, revisions=2):
    doc = Document(repository_id=repo.id if repo else None, workspace_id=workspace.id if workspace else None,
                   title="Spec", author_id=author.id, readiness="in_review")
    db.add(doc)
    db.flush()
    for n in range(1, revisions + 1):
        rev = DocumentRevision(document_id=doc.id, revision_number=n, editor_id=author.id, title=doc.title,
                               content_json={"type": "doc", "content": []}, content_html="<p>x</p>",
                               content_text="x")
        db.add(rev)
        db.flush()
        doc.current_revision_id = rev.id
    db.flush()
    return doc


def _comment(db, doc, author, body, *, rev=2, parent=None, resolved=False):
    c = DocumentComment(document_id=doc.id, author_id=author.id, body=body, revision_number=rev,
                        parent_comment_id=parent.id if parent else None, resolved=resolved)
    db.add(c)
    db.flush()
    return c


@pytest.fixture()
def repo_doc(db, agent):
    repo = Repository(owner_id=agent.id, name=f"r_{uuid.uuid4().hex[:8]}",
                      visibility=RepositoryVisibility.PRIVATE)
    db.add(repo)
    db.flush()
    return repo, _doc(db, agent, repo=repo)


def _base(agent, repo, doc):
    return f"/api/v1/repos/{agent.username}/{repo.name}/documents/{doc.id}/comments"


def test_open_only_lists_exactly_the_threads_that_block_approval(api_client, db, agent, make_user, repo_doc):
    repo, doc = repo_doc
    reviewer = make_user(user_type="human")
    open_t = _comment(db, doc, reviewer, "open on current version")
    reply = _comment(db, doc, agent, "reply in the open thread", parent=open_t)
    done = _comment(db, doc, reviewer, "already resolved", resolved=True)
    _comment(db, doc, agent, "reply in a resolved thread", parent=done)
    _comment(db, doc, reviewer, "on an older version", rev=1)
    legacy = _comment(db, doc, reviewer, "no version recorded", rev=None)

    r = api_client.get(_base(agent, repo, doc), params={"open_only": "true"}, headers=HDR)
    assert r.status_code == 200, r.text
    ids = [c["id"] for c in r.json()]
    assert ids == [str(open_t.id), str(reply.id), str(legacy.id)]
    tops = [c for c in r.json() if c["parent_comment_id"] is None]
    assert len(tops) == open_thread_count(db, doc)          # same count the approval gate uses

    assert len(api_client.get(_base(agent, repo, doc), headers=HDR).json()) == 6   # default: everything


def test_agent_replies_and_resolves_with_api_key(api_client, db, agent, make_user, repo_doc):
    repo, doc = repo_doc
    thread = _comment(db, doc, make_user(user_type="human"), "please clarify the retry rule")

    r = api_client.post(_base(agent, repo, doc), headers=HDR,
                        json={"body": "Clarified in section 3", "parent_comment_id": str(thread.id)})
    assert r.status_code == 200, r.text
    assert r.json()["parent_comment_id"] == str(thread.id)
    assert r.json()["author_username"] == agent.username

    url = f"{_base(agent, repo, doc)}/{thread.id}/resolve"
    for _ in range(2):                                       # a retried resolve stays resolved
        r = api_client.patch(url, params={"resolved": "true"}, headers=HDR)
        assert r.status_code == 200, r.text
        assert r.json()["resolved"] is True
    assert open_thread_count(db, doc) == 0

    r = api_client.patch(url, params={"resolved": "false"}, headers=HDR)
    assert r.json()["resolved"] is False and r.json()["resolved_by_username"] is None


def test_resolve_without_a_value_still_toggles(api_client, db, agent, make_user, repo_doc):
    # The web panel's button sends no value and expects a flip.
    repo, doc = repo_doc
    thread = _comment(db, doc, make_user(user_type="human"), "x")
    url = f"{_base(agent, repo, doc)}/{thread.id}/resolve"
    assert api_client.patch(url, headers=HDR).json()["resolved"] is True
    assert api_client.patch(url, headers=HDR).json()["resolved"] is False


def test_bad_api_key_is_refused(api_client, agent, repo_doc):
    repo, doc = repo_doc
    r = api_client.get(_base(agent, repo, doc), headers={"X-API-Key": "gpc_not_a_real_key"})
    assert r.status_code == 401


def test_workspace_document_threads_with_api_key(api_client, db, agent, owner, make_user, support_ws):
    doc = _doc(db, agent, workspace=support_ws)              # the agent wrote it → may read + comment
    thread = _comment(db, doc, make_user(user_type="human"), "open")
    _comment(db, doc, owner, "resolved", resolved=True)
    base = f"/api/v1/workspaces/{support_ws.slug}/documents/{doc.id}/comments"

    listed = api_client.get(base, params={"open_only": "true"}, headers=HDR)
    assert listed.status_code == 200, listed.text
    assert [c["id"] for c in listed.json()] == [str(thread.id)]

    r = api_client.post(base, headers=HDR, json={"body": "done", "parent_comment_id": str(thread.id)})
    assert r.status_code == 200, r.text
    r = api_client.patch(f"{base}/{thread.id}/resolve", params={"resolved": "true"}, headers=HDR)
    assert r.status_code == 200 and r.json()["resolved"] is True
    assert open_thread_count(db, doc) == 0
