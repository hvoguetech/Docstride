"""Agents reach workspace documents through a repository's document routes (agent-safety
hardening A): the MCP tools always call /repos/{owner}/{repo}/..., and workspace documents have no
repository. Access follows the workspace rules — repo membership never grants a workspace doc.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.document import Document, DocumentRevision
from app.models.workspace import Workspace


def _ws_doc(db, ws, author, title="Workspace policy"):
    doc = Document(workspace_id=ws.id, title=title, author_id=author.id, readiness="draft")
    db.add(doc); db.flush()
    rev = DocumentRevision(document_id=doc.id, revision_number=1, editor_id=author.id, title=title,
                           content_json={"type": "doc", "content": []}, content_html="<p>b</p>",
                           content_text="the body")
    db.add(rev); db.flush()
    doc.current_revision_id = rev.id; db.flush()
    return doc


@pytest.fixture
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _docs(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents"


def test_get_workspace_doc_through_repo(client, db, ws_repo, support_ws, owner):
    doc = _ws_doc(db, support_ws, owner)
    r = client.get(f"{_docs(ws_repo)}/{doc.id}")
    assert r.status_code == 200, r.text
    assert r.json()["scope"] == "workspace" and r.json()["title"] == "Workspace policy"


def test_doc_of_another_workspace_is_404(client, db, ws_repo, make_user):
    other = Workspace(name="Other", slug="other-ws-docs", owner_id=make_user().id)
    db.add(other); db.flush()
    doc = _ws_doc(db, other, make_user())
    assert client.get(f"{_docs(ws_repo)}/{doc.id}").status_code == 404


def test_non_member_gets_403(client, db, ws_repo, support_ws, owner, make_user):
    doc = _ws_doc(db, support_ws, owner)
    client.set_user(make_user())     # not a workspace member, no grant
    assert client.get(f"{_docs(ws_repo)}/{doc.id}").status_code == 403


def test_agent_revision_drafts_a_workspace_doc(client, db, ws_repo, support_ws, owner):
    doc = _ws_doc(db, support_ws, owner)
    url = f"/api/v1/repos/{ws_repo.owner.username}/{ws_repo.name}/agent/documents/{doc.id}/revision"
    r = client.post(url, json={"content_text": "# Policy\n\nNew body", "summary": "rewrite", "draft": True})
    assert r.status_code == 201, r.text
    db.refresh(doc)
    assert doc.draft_revision_id is not None


def test_list_documents_include_workspace(client, db, ws_repo, support_ws, owner, make_spec_doc):
    repo_doc = make_spec_doc()
    ws_doc = _ws_doc(db, support_ws, owner)
    plain = {d["id"] for d in client.get(_docs(ws_repo)).json()["documents"]}
    assert str(repo_doc.id) in plain and str(ws_doc.id) not in plain
    both = {d["id"]: d for d in client.get(_docs(ws_repo), params={"include_workspace": "true"}).json()["documents"]}
    assert both[str(ws_doc.id)]["scope"] == "workspace" and both[str(repo_doc.id)]["scope"] == "repo"


def test_version_label_on_workspace_doc_through_repo(client, db, ws_repo, support_ws, owner):
    doc = _ws_doc(db, support_ws, owner)
    r = client.put(f"{_docs(ws_repo)}/{doc.id}/labels/dev", json={"revision_number": 1})
    assert r.status_code == 200, r.text
