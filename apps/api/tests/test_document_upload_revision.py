"""Same-name re-upload → new revision (option B) + soft-delete invariant for
picked-up documents. See the create_document / delete_document changes."""

import uuid

import pytest

from app.models.document import Document, DocumentRevision
from app.models.agent_trace import AgentRun


def _upload(client, owner, repo, title, text, folder_id=None):
    payload = {"title": title, "content_text": text, "content_html": f"<p>{text}</p>"}
    if folder_id is not None:
        payload["folder_id"] = str(folder_id)
    return client.post(f"/api/v1/repos/{owner}/{repo}/documents", json=payload)


@pytest.fixture()
def names(owner, repo):
    return owner.username, repo.name


def test_same_name_upload_appends_revision(client, db, repo, names):
    o, r = names
    r1 = _upload(client, o, r, "Login Spec", "v1 body")
    assert r1.status_code == 201, r1.text
    doc_id = r1.json()["id"]

    r2 = _upload(client, o, r, "Login Spec", "v2 body")
    assert r2.status_code in (200, 201), r2.text
    # Same document, new revision, latest content wins.
    assert r2.json()["id"] == doc_id
    # The first revision is 0 (initial upload, fd9d9067), so a re-upload is revision 1.
    assert r2.json()["current_revision"]["revision_number"] == r1.json()["current_revision"]["revision_number"] + 1
    assert r2.json()["current_revision"]["content_text"] == "v2 body"

    # Exactly one document with that title; two revisions.
    docs = db.query(Document).filter(
        Document.repository_id == repo.id, Document.title == "Login Spec"
    ).all()
    assert len(docs) == 1
    assert db.query(DocumentRevision).filter(
        DocumentRevision.document_id == doc_id
    ).count() == 2


def test_same_name_upload_rejected_when_locked(client, db, repo, owner, names):
    o, r = names
    doc_id = _upload(client, o, r, "Locked Spec", "v1").json()["id"]
    doc = db.query(Document).filter(Document.id == doc_id).first()
    doc.is_locked = True
    doc.locked_by_id = owner.id
    db.flush()

    resp = _upload(client, o, r, "Locked Spec", "v2 should be rejected")
    assert resp.status_code == 423
    # No new revision was written.
    assert db.query(DocumentRevision).filter(
        DocumentRevision.document_id == doc_id
    ).count() == 1


def test_different_title_creates_new_document(client, db, repo, names):
    o, r = names
    id1 = _upload(client, o, r, "Spec A", "a").json()["id"]
    id2 = _upload(client, o, r, "Spec B", "b").json()["id"]
    assert id1 != id2
    assert db.query(Document).filter(
        Document.repository_id == repo.id, Document.title.in_(["Spec A", "Spec B"])
    ).count() == 2


def test_hard_delete_blocked_when_locked(client, db, repo, owner, names):
    o, r = names
    doc_id = _upload(client, o, r, "Del Locked", "x").json()["id"]
    doc = db.query(Document).filter(Document.id == doc_id).first()
    doc.is_locked = True
    doc.locked_by_id = owner.id
    db.flush()

    resp = client.delete(f"/api/v1/repos/{o}/{r}/documents/{doc_id}")
    assert resp.status_code == 409
    assert db.query(Document).filter(Document.id == doc_id).first() is not None


def test_hard_delete_blocked_when_agent_run_pinned(client, db, repo, names):
    o, r = names
    doc_id = _upload(client, o, r, "Del Pinned", "x").json()["id"]
    doc = db.query(Document).filter(Document.id == doc_id).first()
    # An agent run pinned its spec revision to this doc → it was picked up.
    db.add(AgentRun(spec_revision_id=doc.current_revision_id, status="running"))
    db.flush()

    resp = client.delete(f"/api/v1/repos/{o}/{r}/documents/{doc_id}")
    assert resp.status_code == 409


def test_hard_delete_allowed_for_untouched_draft(client, db, repo, names):
    o, r = names
    doc_id = _upload(client, o, r, "Throwaway Draft", "x").json()["id"]
    resp = client.delete(f"/api/v1/repos/{o}/{r}/documents/{doc_id}")
    assert resp.status_code == 204
    assert db.query(Document).filter(Document.id == doc_id).first() is None
