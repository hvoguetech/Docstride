"""Batch review on documents: collect comments ("Add to review"), then submit them together.

A pending comment is its author's private draft: nobody else sees it, it notifies nobody and it does
not block approval. Submitting the review publishes all of the author's pending comments at once,
stamped with one ``batch_id`` (plus an optional summary comment) so an agent can fetch the whole batch
and apply it in one revision.
"""

from app.models.document import Document
from app.models.mention import Mention
from app.services.comment_threads import open_thread_count

DOC_BODY = {"title": "WS Doc", "content_json": {"type": "doc", "content": []},
            "content_html": "<p>hi</p>", "content_text": "hi"}


def _ws_doc(client, ws):
    r = client.post(f"/api/v1/workspaces/{ws.slug}/documents", json=DOC_BODY)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _ws(ws, doc_id):
    return f"/api/v1/workspaces/{ws.slug}/documents/{doc_id}/comments"


def _repo(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/comments"


def test_pending_comments_are_private_until_submitted(client, owner, repo, make_spec_doc, make_user):
    doc = make_spec_doc()
    url = _repo(owner, repo, doc)
    a = client.post(url, json={"body": "tighten this", "anchor_text": "hi", "pending": True})
    assert a.status_code == 200 and a.json()["pending"] is True
    client.post(url, json={"body": "and this", "pending": True})

    # The author sees their drafts; someone else sees nothing yet.
    mine = client.get(url).json()
    assert len(mine) == 2 and all(c["pending"] for c in mine)
    reader = make_user(user_type="human")
    client.set_user(reader)
    assert client.get(url).json() == []

    # Submitting publishes both, with one shared batch id and the summary as a third comment.
    client.set_user(owner)
    r = client.post(f"{url}/submit-review", json={"summary": "Overall: close"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["count"] == 3
    client.set_user(reader)
    seen = client.get(url).json()
    assert len(seen) == 3
    assert {c["batch_id"] for c in seen} == {out["batch_id"]}
    assert not any(c["pending"] for c in seen)


def test_pending_comment_does_not_block_approval_until_submitted(client, owner, repo, make_spec_doc, db):
    doc = make_spec_doc()
    client.post(_repo(owner, repo, doc), json={"body": "draft note", "pending": True})
    assert open_thread_count(db, db.get(Document, doc.id)) == 0
    # open_only = what blocks approval, so the author's own draft isn't in it either.
    assert client.get(_repo(owner, repo, doc), params={"open_only": "true"}).json() == []
    assert client.post(f"{_repo(owner, repo, doc)}/submit-review", json={}).status_code == 200
    assert open_thread_count(db, db.get(Document, doc.id)) == 1


def test_mentions_notify_only_on_submit(client, support_ws, db, make_user):
    doc_id = _ws_doc(client, support_ws)
    make_user(user_type="human", username="batchfriend")
    c = client.post(_ws(support_ws, doc_id), json={"body": "cc @batchfriend", "pending": True}).json()
    assert db.query(Mention).filter(Mention.source_id == c["id"]).count() == 0
    client.post(f"{_ws(support_ws, doc_id)}/submit-review", json={})
    assert db.query(Mention).filter(Mention.source_id == c["id"]).count() == 1


def test_submit_only_sends_the_callers_own_drafts(client, owner, repo, make_spec_doc, make_user):
    doc = make_spec_doc()
    url = _repo(owner, repo, doc)
    other = make_user(user_type="human")
    client.set_user(other)
    theirs = client.post(url, json={"body": "theirs", "pending": True}).json()
    client.set_user(owner)
    client.post(url, json={"body": "mine", "pending": True})
    r = client.post(f"{url}/submit-review", json={})
    assert r.status_code == 200 and r.json()["count"] == 1
    client.set_user(other)
    still = {c["id"]: c for c in client.get(url).json()}
    assert still[theirs["id"]]["pending"] is True


def test_submit_with_nothing_pending_is_400(client, owner, repo, make_spec_doc, support_ws):
    doc = make_spec_doc()
    assert client.post(f"{_repo(owner, repo, doc)}/submit-review", json={}).status_code == 400
    doc_id = _ws_doc(client, support_ws)
    assert client.post(f"{_ws(support_ws, doc_id)}/submit-review", json={"summary": "  "}).status_code == 400


def test_comments_posted_directly_have_no_batch(client, support_ws):
    doc_id = _ws_doc(client, support_ws)
    client.post(_ws(support_ws, doc_id), json={"body": "single"})
    [c] = client.get(_ws(support_ws, doc_id)).json()
    assert c["pending"] is False and c["batch_id"] is None
