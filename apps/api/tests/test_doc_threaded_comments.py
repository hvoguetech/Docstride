"""Threaded comments (replies) + reactions on PRDs — atlas #599 (collaborative PRD writing)."""
from __future__ import annotations


def _c(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}/comments"


def test_reply_threading(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    root = client.post(_c(owner, repo, doc), json={"body": "top-level"}).json()
    assert root["parent_comment_id"] is None and root["reactions"] == {}
    reply = client.post(_c(owner, repo, doc), json={"body": "a reply", "parent_comment_id": root["id"]})
    assert reply.status_code == 200 and reply.json()["parent_comment_id"] == root["id"]
    by = {c["id"]: c for c in client.get(_c(owner, repo, doc)).json()}
    assert by[reply.json()["id"]]["parent_comment_id"] == root["id"]
    assert by[root["id"]]["parent_comment_id"] is None


def test_reply_to_missing_parent_404(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    r = client.post(_c(owner, repo, doc),
                    json={"body": "orphan", "parent_comment_id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 404


def test_reaction_toggle_and_list(client, owner, repo, make_spec_doc):
    doc = make_spec_doc()
    cid = client.post(_c(owner, repo, doc), json={"body": "react to me"}).json()["id"]
    url = f"{_c(owner, repo, doc)}/{cid}/reactions"
    r1 = client.post(url, json={"emoji": "👍"})
    assert r1.status_code == 200 and r1.json()["reactions"]["👍"] == {"count": 1, "mine": True}
    lst = {c["id"]: c for c in client.get(_c(owner, repo, doc)).json()}
    assert lst[cid]["reactions"]["👍"]["count"] == 1
    r2 = client.post(url, json={"emoji": "👍"})              # toggle off
    assert r2.json()["reactions"] == {}
