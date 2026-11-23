"""Files on comments of a workspace document (comment box: paste, drop or pick a file).

Workspace documents have no repository, so these files belong to the workspace
(``attachments.workspace_id``). Upload → link on comment → list → download, plus who can do what.
"""

from app.models.attachment import Attachment

PNG = b"\x89PNG\r\n\x1a\n\x00\x00fake-image-bytes"
DOC_BODY = {"title": "WS Doc", "content_json": {"type": "doc", "content": []},
            "content_html": "<p>hi</p>", "content_text": "hi"}


def _doc(client, ws):
    r = client.post(f"/api/v1/workspaces/{ws.slug}/documents", json=DOC_BODY)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _base(ws, doc_id):
    return f"/api/v1/workspaces/{ws.slug}/documents/{doc_id}"


def _upload(client, ws, doc_id, name="shot.png", content=PNG, ct="image/png"):
    return client.post(f"{_base(ws, doc_id)}/attachments", files={"file": (name, content, ct)})


def test_upload_belongs_to_the_workspace_and_has_no_repository(client, support_ws, db):
    doc_id = _doc(client, support_ws)
    r = _upload(client, support_ws, doc_id)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["filename"] == "shot.png" and j["is_image"] is True and j["size"] == len(PNG)
    assert j["url"].endswith(f"/attachments/{j['id']}/download") or j["url"].startswith("http")
    row = db.query(Attachment).filter(Attachment.id == j["id"]).first()
    assert row.workspace_id == support_ws.id and row.repository_id is None
    assert row.source_id is None  # unlinked until a comment carries it


def test_upload_rejects_denied_type_empty_and_oversize(client, support_ws, monkeypatch):
    doc_id = _doc(client, support_ws)
    bad = _upload(client, support_ws, doc_id, name="setup.exe", content=b"MZ", ct="application/octet-stream")
    assert bad.status_code == 400 and "not allowed" in bad.json()["detail"].lower()
    assert _upload(client, support_ws, doc_id, content=b"").status_code == 400
    monkeypatch.setattr("app.services.attachments.MAX_ATTACHMENT_BYTES", 5)
    assert _upload(client, support_ws, doc_id, content=b"0123456789").status_code == 413


def test_comment_links_files_and_lists_them(client, support_ws, db):
    doc_id = _doc(client, support_ws)
    up = _upload(client, support_ws, doc_id).json()
    pdf = _upload(client, support_ws, doc_id, name="notes.pdf", content=b"%PDF-1.4 x", ct="application/pdf").json()
    r = client.post(f"{_base(support_ws, doc_id)}/comments",
                    json={"body": "see these", "attachment_ids": [up["id"], pdf["id"]]})
    assert r.status_code == 200, r.text
    made = r.json()
    assert sorted(a["filename"] for a in made["attachments"]) == ["notes.pdf", "shot.png"]
    row = db.query(Attachment).filter(Attachment.id == up["id"]).first()
    assert row.source_type == "doc_comment" and str(row.source_id) == made["id"]
    listed = {c["id"]: c for c in client.get(f"{_base(support_ws, doc_id)}/comments").json()}
    got = listed[made["id"]]["attachments"]
    assert sorted(a["filename"] for a in got) == ["notes.pdf", "shot.png"]
    assert {a["filename"]: a["is_image"] for a in got} == {"shot.png": True, "notes.pdf": False}


def test_files_list_in_the_order_they_were_uploaded(client, support_ws, db):
    from datetime import datetime, timedelta, timezone
    doc_id = _doc(client, support_ws)
    first = _upload(client, support_ws, doc_id, name="zzz-first.png").json()
    second = _upload(client, support_ws, doc_id, name="aaa-second.png").json()
    now = datetime.now(timezone.utc)
    for att_id, when in ((first["id"], now - timedelta(minutes=5)), (second["id"], now)):
        db.query(Attachment).filter(Attachment.id == att_id).update({"created_at": when})
    db.flush()
    made = client.post(f"{_base(support_ws, doc_id)}/comments",
                       json={"body": "x", "attachment_ids": [second["id"], first["id"]]}).json()
    assert [a["filename"] for a in made["attachments"]] == ["zzz-first.png", "aaa-second.png"]


def test_a_comment_without_files_has_an_empty_list(client, support_ws):
    doc_id = _doc(client, support_ws)
    made = client.post(f"{_base(support_ws, doc_id)}/comments", json={"body": "plain"}).json()
    assert made["attachments"] == []


def test_reply_can_carry_files(client, support_ws):
    doc_id = _doc(client, support_ws)
    root = client.post(f"{_base(support_ws, doc_id)}/comments", json={"body": "top"}).json()
    up = _upload(client, support_ws, doc_id).json()
    reply = client.post(f"{_base(support_ws, doc_id)}/comments",
                        json={"body": "re", "parent_comment_id": root["id"], "attachment_ids": [up["id"]]}).json()
    assert reply["parent_comment_id"] == root["id"] and len(reply["attachments"]) == 1


def test_download_returns_the_bytes_for_a_commented_file(client, support_ws):
    doc_id = _doc(client, support_ws)
    up = _upload(client, support_ws, doc_id).json()
    client.post(f"{_base(support_ws, doc_id)}/comments", json={"body": "x", "attachment_ids": [up["id"]]})
    r = client.get(f"{_base(support_ws, doc_id)}/attachments/{up['id']}/download")
    assert r.status_code == 200 and r.content == PNG
    assert r.headers["content-type"].startswith("image/png")
    assert r.headers["x-content-type-options"] == "nosniff"


def test_download_never_shows_a_page_or_svg_inline(client, support_ws):
    doc_id = _doc(client, support_ws)
    up = _upload(client, support_ws, doc_id, name="x.html", content=b"<script>1</script>", ct="text/html").json()
    client.post(f"{_base(support_ws, doc_id)}/comments", json={"body": "x", "attachment_ids": [up["id"]]})
    r = client.get(f"{_base(support_ws, doc_id)}/attachments/{up['id']}/download")
    assert r.headers["content-disposition"].startswith("attachment")


def test_unsent_upload_downloads_for_its_uploader_only(client, support_ws, make_user):
    doc_id = _doc(client, support_ws)
    up = _upload(client, support_ws, doc_id).json()
    url = f"{_base(support_ws, doc_id)}/attachments/{up['id']}/download"
    assert client.get(url).status_code == 200            # the uploader, before sending the comment
    client.set_user(make_user(user_type="human"))        # someone else (not in the workspace)
    assert client.get(url).status_code == 403


def test_outsider_cannot_upload_or_download(client, support_ws, make_user):
    doc_id = _doc(client, support_ws)
    up = _upload(client, support_ws, doc_id).json()
    client.post(f"{_base(support_ws, doc_id)}/comments", json={"body": "x", "attachment_ids": [up["id"]]})
    client.set_user(make_user(user_type="human"))
    assert _upload(client, support_ws, doc_id).status_code == 403
    assert client.get(f"{_base(support_ws, doc_id)}/attachments/{up['id']}/download").status_code == 403


def test_file_from_another_document_is_not_served_here(client, support_ws):
    a, b = _doc(client, support_ws), _doc(client, support_ws)
    up = _upload(client, support_ws, a).json()
    client.post(f"{_base(support_ws, a)}/comments", json={"body": "x", "attachment_ids": [up["id"]]})
    assert client.get(f"{_base(support_ws, b)}/attachments/{up['id']}/download").status_code == 404


def test_cannot_claim_someone_elses_upload(client, support_ws, db, make_user, owner):
    doc_id = _doc(client, support_ws)
    up = _upload(client, support_ws, doc_id).json()      # uploaded by the owner
    # a second workspace member comments, naming the owner's unsent file
    other = make_user(user_type="human")
    row = db.query(Attachment).filter(Attachment.id == up["id"]).first()
    row.uploader_id = other.id                           # as if `other` had uploaded it, not the commenter
    db.flush()
    made = client.post(f"{_base(support_ws, doc_id)}/comments",
                       json={"body": "mine?", "attachment_ids": [up["id"]]}).json()
    assert made["attachments"] == []                      # not linked: the commenter did not upload it
    assert db.query(Attachment).filter(Attachment.id == up["id"]).first().source_id is None


def test_repo_document_comments_still_take_files(client, db, repo, owner, make_spec_doc):
    """The repository path is unchanged: upload to the repo, link on a repo document comment."""
    doc = make_spec_doc()
    up = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/attachments",
                     files={"file": ("a.png", PNG, "image/png")}).json()
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/comments",
                    json={"body": "hi", "attachment_ids": [up["id"]]})
    assert r.status_code == 200 and [a["filename"] for a in r.json()["attachments"]] == ["a.png"]
    row = db.query(Attachment).filter(Attachment.id == up["id"]).first()
    assert row.repository_id == repo.id and row.workspace_id is None
