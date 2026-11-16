"""Edit and delete your own comments on a workspace document.

Only the author may change a comment. Editing rewrites the text and marks it edited; deleting removes
the comment with its files and @mentions, and refuses when someone else has replied.
"""

from app.models.attachment import Attachment
from app.models.document import DocumentComment
from app.models.mention import Mention

DOC_BODY = {"title": "WS Doc", "content_json": {"type": "doc", "content": []},
            "content_html": "<p>hi</p>", "content_text": "hi"}
PNG = b"\x89PNG\r\n\x1a\n\x00\x00fake-image-bytes"


def _doc(client, ws):
    r = client.post(f"/api/v1/workspaces/{ws.slug}/documents", json=DOC_BODY)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _base(ws, doc_id):
    return f"/api/v1/workspaces/{ws.slug}/documents/{doc_id}"


def _comment(client, ws, doc_id, body="first", **extra):
    r = client.post(f"{_base(ws, doc_id)}/comments", json={"body": body, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _by_other(db, make_user, doc_id, body="theirs", parent=None):
    other = make_user(user_type="human")
    row = DocumentComment(document_id=doc_id, author_id=other.id, body=body, parent_comment_id=parent)
    db.add(row)
    db.flush()
    return row


def test_author_edits_text_and_it_is_marked_edited(client, support_ws):
    doc_id = _doc(client, support_ws)
    made = _comment(client, support_ws, doc_id)
    assert made["edited_at"] is None
    r = client.patch(f"{_base(support_ws, doc_id)}/comments/{made['id']}", json={"body": "  second  "})
    assert r.status_code == 200, r.text
    assert r.json()["body"] == "second" and r.json()["edited_at"]
    listed = {c["id"]: c for c in client.get(f"{_base(support_ws, doc_id)}/comments").json()}
    assert listed[made["id"]]["body"] == "second" and listed[made["id"]]["edited_at"]


def test_saving_unchanged_text_does_not_mark_edited(client, support_ws):
    doc_id = _doc(client, support_ws)
    made = _comment(client, support_ws, doc_id, body="same")
    r = client.patch(f"{_base(support_ws, doc_id)}/comments/{made['id']}", json={"body": "same"})
    assert r.status_code == 200 and r.json()["edited_at"] is None


def test_edit_rejects_empty_text(client, support_ws):
    doc_id = _doc(client, support_ws)
    made = _comment(client, support_ws, doc_id)
    for bad in ("", "   "):
        assert client.patch(f"{_base(support_ws, doc_id)}/comments/{made['id']}",
                            json={"body": bad}).status_code == 422
    assert client.get(f"{_base(support_ws, doc_id)}/comments").json()[0]["body"] == "first"


def test_edit_keeps_files(client, support_ws):
    doc_id = _doc(client, support_ws)
    up = client.post(f"{_base(support_ws, doc_id)}/attachments",
                     files={"file": ("shot.png", PNG, "image/png")}).json()
    made = _comment(client, support_ws, doc_id, attachment_ids=[up["id"]])
    client.patch(f"{_base(support_ws, doc_id)}/comments/{made['id']}", json={"body": "new text"})
    listed = client.get(f"{_base(support_ws, doc_id)}/comments").json()
    assert [a["filename"] for a in listed[0]["attachments"]] == ["shot.png"]


def test_cannot_edit_or_delete_someone_elses_comment(client, support_ws, db, make_user):
    doc_id = _doc(client, support_ws)
    theirs = _by_other(db, make_user, doc_id)
    url = f"{_base(support_ws, doc_id)}/comments/{theirs.id}"
    assert client.patch(url, json={"body": "hijack"}).status_code == 403
    assert client.delete(url).status_code == 403
    db.refresh(theirs)
    assert theirs.body == "theirs" and theirs.edited_at is None


def test_comment_on_another_document_is_404(client, support_ws):
    a, b = _doc(client, support_ws), _doc(client, support_ws)
    made = _comment(client, support_ws, a)
    assert client.patch(f"{_base(support_ws, b)}/comments/{made['id']}", json={"body": "x"}).status_code == 404
    assert client.delete(f"{_base(support_ws, b)}/comments/{made['id']}").status_code == 404


def test_outsider_cannot_edit_or_delete(client, support_ws, make_user):
    doc_id = _doc(client, support_ws)
    made = _comment(client, support_ws, doc_id)
    client.set_user(make_user(user_type="human"))
    url = f"{_base(support_ws, doc_id)}/comments/{made['id']}"
    assert client.patch(url, json={"body": "x"}).status_code == 403
    assert client.delete(url).status_code == 403


def test_delete_removes_comment_files_and_mentions(client, support_ws, db, make_user):
    doc_id = _doc(client, support_ws)
    up = client.post(f"{_base(support_ws, doc_id)}/attachments",
                     files={"file": ("shot.png", PNG, "image/png")}).json()
    friend = make_user(user_type="human", username="friendly")
    made = _comment(client, support_ws, doc_id, body="hi @friendly", attachment_ids=[up["id"]])
    assert db.query(Mention).filter(Mention.source_id == made["id"]).count() == 1
    r = client.delete(f"{_base(support_ws, doc_id)}/comments/{made['id']}")
    assert r.status_code == 204
    assert client.get(f"{_base(support_ws, doc_id)}/comments").json() == []
    assert db.query(Attachment).filter(Attachment.id == up["id"]).count() == 0
    assert db.query(Mention).filter(Mention.source_id == made["id"]).count() == 0


def test_delete_takes_the_authors_own_replies_with_it(client, support_ws, db):
    doc_id = _doc(client, support_ws)
    top = _comment(client, support_ws, doc_id)
    mid = _comment(client, support_ws, doc_id, body="mid", parent_comment_id=top["id"])
    _comment(client, support_ws, doc_id, body="leaf", parent_comment_id=mid["id"])
    assert client.delete(f"{_base(support_ws, doc_id)}/comments/{top['id']}").status_code == 204
    assert client.get(f"{_base(support_ws, doc_id)}/comments").json() == []


def test_delete_refused_when_someone_else_replied(client, support_ws, db, make_user):
    doc_id = _doc(client, support_ws)
    top = _comment(client, support_ws, doc_id)
    _by_other(db, make_user, doc_id, parent=top["id"])
    r = client.delete(f"{_base(support_ws, doc_id)}/comments/{top['id']}")
    assert r.status_code == 409 and "replied" in r.json()["detail"]
    assert len(client.get(f"{_base(support_ws, doc_id)}/comments").json()) == 2


def test_deleting_own_reply_leaves_the_thread(client, support_ws):
    doc_id = _doc(client, support_ws)
    top = _comment(client, support_ws, doc_id)
    reply = _comment(client, support_ws, doc_id, body="r", parent_comment_id=top["id"])
    assert client.delete(f"{_base(support_ws, doc_id)}/comments/{reply['id']}").status_code == 204
    assert [c["id"] for c in client.get(f"{_base(support_ws, doc_id)}/comments").json()] == [top["id"]]
