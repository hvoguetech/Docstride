"""Typed artifacts — API behaviour (needs the dev Postgres, like the rest of the suite)."""

import pytest

from app.models.document import Document, DocumentRevision


@pytest.fixture()
def names(owner, repo):
    return owner.username, repo.name


def _create(client, o, r, **payload):
    return client.post(f"/api/v1/repos/{o}/{r}/documents", json=payload)


def test_default_kind_is_markdown(client, db, names):
    o, r = names
    resp = _create(client, o, r, title="Plain spec", content_text="hello", content_html="<p>hello</p>")
    assert resp.status_code == 201, resp.text
    assert resp.json()["artifact_kind"] == "markdown"
    assert resp.json()["current_revision"]["content_text"] == "hello"


def test_create_visual_kind_with_starter_content(client, db, names):
    o, r = names
    resp = _create(client, o, r, title="Login flow", artifact_kind="mermaid")
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["artifact_kind"] == "mermaid"
    assert body["current_revision"]["content_json"]["source"].startswith("flowchart")
    assert body["current_revision"]["content_html"] == ""


def test_unknown_kind_and_bad_content_are_422(client, names):
    o, r = names
    assert _create(client, o, r, title="x", artifact_kind="spreadsheet").status_code == 422
    assert _create(client, o, r, title="y", artifact_kind="excalidraw",
                   content_json={"elements": "nope"}).status_code == 422


def test_revision_validated_by_kind(client, db, names):
    o, r = names
    doc_id = _create(client, o, r, title="Schema", artifact_kind="datamodel").json()["id"]
    ok = client.post(f"/api/v1/repos/{o}/{r}/documents/{doc_id}/revisions",
                     json={"content_json": {"source": "model A { id Int @id }", "layout": {"A": {"x": 1, "y": 2}}}})
    assert ok.status_code == 201, ok.text
    assert ok.json()["content_text"] == "model A { id Int @id }"
    bad = client.post(f"/api/v1/repos/{o}/{r}/documents/{doc_id}/revisions",
                      json={"content_json": {"layout": {}}})
    assert bad.status_code == 422
    section = client.post(f"/api/v1/repos/{o}/{r}/documents/{doc_id}/revisions",
                          json={"section_title": "Goal", "section_content": "## Goal\nx"})
    assert section.status_code == 422


def test_same_title_different_kind_conflicts(client, names):
    o, r = names
    assert _create(client, o, r, title="Checkout", content_text="spec").status_code == 201
    assert _create(client, o, r, title="Checkout", artifact_kind="mockup").status_code == 409


def test_list_filters_by_kind(client, names):
    o, r = names
    _create(client, o, r, title="Doc A", content_text="a")
    _create(client, o, r, title="Mock A", artifact_kind="mockup")
    _create(client, o, r, title="Draw A", artifact_kind="excalidraw")
    resp = client.get(f"/api/v1/repos/{o}/{r}/documents", params={"kind": "mockup,excalidraw"})
    assert resp.status_code == 200
    kinds = {d["artifact_kind"] for d in resp.json()["documents"]}
    assert kinds == {"mockup", "excalidraw"}
    assert client.get(f"/api/v1/repos/{o}/{r}/documents", params={"kind": "nope"}).status_code == 422


def test_agent_artifact_revision_endpoint(client, db, names, owner):
    o, r = names
    doc_id = _create(client, o, r, title="Arch", artifact_kind="excalidraw").json()["id"]
    resp = client.post(f"/api/v1/repos/{o}/{r}/agent/documents/{doc_id}/artifact-revision",
                       json={"content_json": {"elements": [{"type": "text", "text": "Gateway"}]}})
    assert resp.status_code == 201, resp.text
    assert resp.json()["revision_number"] == 2
    rev = db.query(DocumentRevision).filter(DocumentRevision.document_id == doc_id,
                                            DocumentRevision.revision_number == 2).first()
    assert rev.content_text == "Gateway"
    doc = db.query(Document).filter(Document.id == doc_id).first()
    doc.is_locked = True
    doc.locked_by_id = owner.id
    db.flush()
    locked = client.post(f"/api/v1/repos/{o}/{r}/agent/documents/{doc_id}/artifact-revision",
                         json={"content_json": {"elements": []}})
    assert locked.status_code == 409
    spec_id = _create(client, o, r, title="Spec only", content_text="s").json()["id"]
    assert client.post(f"/api/v1/repos/{o}/{r}/agent/documents/{spec_id}/artifact-revision",
                       json={"content_json": {"elements": []}}).status_code == 422
