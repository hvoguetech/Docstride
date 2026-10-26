"""Attach from inside Atlas (not just upload from the computer): workspace files, files already on the
issue (attachments + artifacts), version-pinned documents, and links — on comments and the issue body.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.artifact import Artifact
from app.models.attachment import Attachment
from app.models.document import DocumentRevision
from app.models.file import FileAsset, FileVersion
from app.services.object_store import blob_store

PDF = b"%PDF-1.4 fake pdf bytes"


@pytest.fixture
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _base(owner, repo) -> str:
    return f"/api/v1/repos/{owner.username}/{repo.name}"


def _workspace_file(db, ws, owner, name="brief.pdf", data=PDF) -> FileAsset:
    fa = FileAsset(workspace_id=ws.id, folder_id=None, name=name, uploader_id=owner.id)
    db.add(fa)
    db.flush()
    key = f"test/{fa.id}/{name}"
    blob_store.put_bytes(key, data, "application/pdf")
    import hashlib
    v = FileVersion(file_asset_id=fa.id, version_number=1, storage_key=key, mime_type="application/pdf",
                    size_bytes=len(data), checksum=hashlib.sha256(data).hexdigest(), uploader_id=owner.id)
    db.add(v)
    db.flush()
    fa.current_version_id = v.id
    db.flush()
    return fa


def test_attach_workspace_file_copies_bytes(client, owner, ws_repo, support_ws, db):
    fa = _workspace_file(db, support_ws, owner)
    r = client.post(f"{_base(owner, ws_repo)}/attachments/from-file", json={"source": "workspace_file", "id": str(fa.id)})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["kind"] == "file" and j["filename"] == "brief.pdf" and j["size"] == len(PDF)
    att = db.query(Attachment).filter(Attachment.id == j["id"]).first()
    ver = db.query(FileVersion).filter(FileVersion.id == fa.current_version_id).first()
    assert att.blob_key != ver.storage_key              # an independent copy…
    blob_store.delete(ver.storage_key)                   # …so deleting the original doesn't break it
    assert blob_store.get_bytes(att.blob_key) == PDF


def test_attach_file_from_another_workspace_404(client, owner, ws_repo, make_user, db):
    from app.models.workspace import Workspace
    other = Workspace(name="Other", slug="other-ws-x", owner_id=make_user().id)
    db.add(other)
    db.flush()
    fa = _workspace_file(db, other, owner)
    r = client.post(f"{_base(owner, ws_repo)}/attachments/from-file", json={"source": "workspace_file", "id": str(fa.id)})
    assert r.status_code == 404


def test_attach_document_pins_version(client, owner, ws_repo, make_spec_doc, db):
    doc = make_spec_doc()       # v1 current
    r = client.post(f"{_base(owner, ws_repo)}/attachments/document", json={"document_id": str(doc.id)})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["kind"] == "document" and j["revision_number"] == 1 and j["title"] == doc.title
    assert j["url"].endswith(f"/docs/{doc.id}?v=1")
    bad = client.post(f"{_base(owner, ws_repo)}/attachments/document", json={"document_id": str(doc.id), "revision_number": 9})
    assert bad.status_code == 404


def test_attach_link(client, owner, ws_repo):
    r = client.post(f"{_base(owner, ws_repo)}/attachments/link", json={"url": "https://figma.com/file/abc", "title": "Checkout flow"})
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "link" and r.json()["url"] == "https://figma.com/file/abc" and r.json()["title"] == "Checkout flow"
    assert client.post(f"{_base(owner, ws_repo)}/attachments/link", json={"url": "javascript:alert(1)"}).status_code == 422


def test_reuse_a_file_already_on_the_issue(client, owner, ws_repo, make_issue, db):
    issue = make_issue()
    up = client.post(f"{_base(owner, ws_repo)}/attachments", files={"file": ("log.txt", b"hello", "text/plain")}).json()
    client.post(f"{_base(owner, ws_repo)}/issues/{issue.number}/comments", json={"body": "log", "attachment_ids": [up["id"]]})
    listing = client.get(f"{_base(owner, ws_repo)}/attachments/attachable", params={"issue_number": issue.number}).json()
    assert any(f["id"] == up["id"] and f["source"] == "attachment" for f in listing["issue_files"])
    r = client.post(f"{_base(owner, ws_repo)}/attachments/from-file", json={"source": "attachment", "id": up["id"]})
    assert r.status_code == 200 and r.json()["id"] != up["id"]


def test_attachable_lists_workspace_docs_and_files(client, owner, ws_repo, support_ws, make_spec_doc, db):
    doc = make_spec_doc()
    fa = _workspace_file(db, support_ws, owner, name="research.pdf")
    j = client.get(f"{_base(owner, ws_repo)}/attachments/attachable").json()
    assert any(d["id"] == str(doc.id) and d["current_revision_number"] == 1 for d in j["documents"])
    assert any(f["id"] == str(fa.id) and f["name"] == "research.pdf" for f in j["files"])


def test_issue_body_attachments_can_be_added_on_update(client, owner, ws_repo, make_issue, make_spec_doc, db):
    issue = make_issue()
    doc = make_spec_doc()
    att = client.post(f"{_base(owner, ws_repo)}/attachments/document", json={"document_id": str(doc.id)}).json()
    r = client.patch(f"{_base(owner, ws_repo)}/issues/{issue.number}", json={"attachment_ids": [att["id"]]})
    assert r.status_code == 200, r.text
    body = client.get(f"{_base(owner, ws_repo)}/issues/{issue.number}").json()
    assert [a["kind"] for a in body["attachments"]] == ["document"]


def test_download_of_a_link_redirects_to_it(client, owner, ws_repo):
    att = client.post(f"{_base(owner, ws_repo)}/attachments/link", json={"url": "https://example.com/x"}).json()
    r = client.get(f"{_base(owner, ws_repo)}/attachments/{att['id']}/download", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "https://example.com/x"
