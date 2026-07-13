"""Attachments (atlas #156): upload + validation + link-on-save + download + scoping."""

from app.models.attachment import Attachment

PNG = b"\x89PNG\r\n\x1a\n\x00\x00fake-image-bytes"


def _upload(client, repo, owner, name="shot.png", content=PNG, ct="image/png"):
    return client.post(
        f"/api/v1/repos/{owner.username}/{repo.name}/attachments",
        files={"file": (name, content, ct)},
    )


def _comment_url(repo, owner, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}/comments"


def _issues_url(repo, owner):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues"


def test_upload_returns_metadata(client, repo, owner):
    r = _upload(client, repo, owner)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["id"] and j["filename"] == "shot.png"
    assert j["is_image"] is True
    assert j["size"] == len(PNG)
    assert j["url"]  # a download url (proxy on local driver)


def test_upload_rejects_denied_type(client, repo, owner):
    r = _upload(client, repo, owner, name="evil.exe", content=b"MZ...", ct="application/octet-stream")
    assert r.status_code == 400, r.text
    assert "not allowed" in r.json()["detail"].lower()


def test_upload_rejects_empty(client, repo, owner):
    r = _upload(client, repo, owner, content=b"")
    assert r.status_code == 400, r.text


def test_upload_rejects_oversize(client, repo, owner, monkeypatch):
    monkeypatch.setattr("app.services.attachments.MAX_ATTACHMENT_BYTES", 5)
    r = _upload(client, repo, owner, content=b"0123456789")  # 10 > 5
    assert r.status_code == 413, r.text


def test_comment_links_attachment(client, db, repo, owner, make_issue):
    att_id = _upload(client, repo, owner).json()["id"]
    issue = make_issue()

    resp = client.post(_comment_url(repo, owner, issue.number),
                       json={"body": "see screenshot", "attachment_ids": [att_id]})
    assert resp.status_code == 201, resp.text
    comment_id = resp.json()["id"]

    att = db.query(Attachment).filter(Attachment.id == att_id).first()
    assert att.source_type == "issue_comment"
    assert str(att.source_id) == comment_id


def test_issue_body_links_attachment(client, db, repo, owner):
    att_id = _upload(client, repo, owner).json()["id"]
    created = client.post(_issues_url(repo, owner),
                         json={"title": "bug", "body": "repro attached", "attachment_ids": [att_id]})
    assert created.status_code == 201, created.text
    issue_id = created.json()["id"]

    att = db.query(Attachment).filter(Attachment.id == att_id).first()
    assert att.source_type == "issue_body"
    assert str(att.source_id) == issue_id


def test_link_ignores_unknown_id(client, db, repo, owner, make_issue):
    import uuid
    issue = make_issue()
    # A bogus attachment id must not error the comment nor link anything.
    resp = client.post(_comment_url(repo, owner, issue.number),
                       json={"body": "hi", "attachment_ids": [str(uuid.uuid4())]})
    assert resp.status_code == 201, resp.text


def test_download_streams_bytes(client, repo, owner):
    att_id = _upload(client, repo, owner).json()["id"]
    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/attachments/{att_id}/download")
    assert r.status_code == 200, r.text
    assert r.content == PNG


# ── #157: attachments exposed on reads ────────────────────────────────────────

def test_comment_read_includes_attachments(client, db, repo, owner, make_issue):
    att = _upload(client, repo, owner).json()
    issue = make_issue()
    client.post(_comment_url(repo, owner, issue.number),
                json={"body": "shot", "attachment_ids": [att["id"]]})

    r = client.get(_comment_url(repo, owner, issue.number))
    assert r.status_code == 200, r.text
    comment = r.json()[0]
    assert len(comment["attachments"]) == 1
    a = comment["attachments"][0]
    assert a["id"] == att["id"] and a["filename"] == "shot.png" and a["is_image"] is True
    assert a["url"]


def test_issue_detail_includes_body_attachments(client, db, repo, owner):
    att = _upload(client, repo, owner, name="repro.txt", content=b"steps", ct="text/plain").json()
    created = client.post(_issues_url(repo, owner),
                         json={"title": "bug", "body": "see file", "attachment_ids": [att["id"]]})
    number = created.json()["number"]

    r = client.get(f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}")
    assert r.status_code == 200, r.text
    body_atts = r.json()["attachments"]
    assert len(body_atts) == 1 and body_atts[0]["filename"] == "repro.txt" and body_atts[0]["is_image"] is False
