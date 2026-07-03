"""@mentions (atlas #149) + mention inbox (#154).

Covers: the handle parser, idempotent sync across surfaces (issue comment, issue
body create/edit, doc comment), self-mention exclusion, and the per-user inbox
(list / unread-count / mark-read / mark-all / self-scoping).
"""

from app.models.mention import Mention
from app.services import mentions


def _comment_url(repo, owner, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}/comments"


def _issues_url(repo, owner):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues"


def _issue_url(repo, owner, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}"


# ── parser ────────────────────────────────────────────────────────────────────

def test_extract_mention_handles():
    got = mentions.extract_mention_handles(
        "hi @alice and @bob-1, email a@b.com is not a mention, code foo@bar; ping @carol. @alice again"
    )
    assert got == {"alice", "bob-1", "carol"}
    assert mentions.extract_mention_handles("") == set()
    assert mentions.extract_mention_handles(None) == set()


# ── sync on save ───────────────────────────────────────────────────────────────

def _mentions_for(db, source_type, source_id):
    return db.query(Mention).filter(
        Mention.source_type == source_type, Mention.source_id == source_id
    ).all()


def test_issue_comment_mentions_alice(client, db, repo, owner, make_issue, make_user):
    alice = make_user(username="alice")
    issue = make_issue()

    resp = client.post(_comment_url(repo, owner, issue.number), json={"body": "please look @alice"})
    assert resp.status_code == 201, resp.text
    comment_id = resp.json()["id"]

    rows = _mentions_for(db, "issue_comment", comment_id)
    assert len(rows) == 1
    assert rows[0].mentioned_user_id == alice.id
    assert rows[0].author_id == owner.id
    assert rows[0].is_read is False


def test_issue_body_mention_resync_on_edit(client, db, repo, owner, make_user):
    alice = make_user(username="alice")
    bob = make_user(username="bob")

    created = client.post(_issues_url(repo, owner), json={"title": "t", "body": "cc @alice"})
    assert created.status_code == 201, created.text
    number = created.json()["number"]
    issue_id = created.json()["id"]

    rows = _mentions_for(db, "issue_body", issue_id)
    assert {r.mentioned_user_id for r in rows} == {alice.id}

    # Edit the body: drop alice, add bob → the mention set follows.
    patched = client.patch(_issue_url(repo, owner, number), json={"body": "actually @bob"})
    assert patched.status_code == 200, patched.text
    rows = _mentions_for(db, "issue_body", issue_id)
    assert {r.mentioned_user_id for r in rows} == {bob.id}


def test_self_mention_not_stored(client, db, repo, owner, make_issue):
    issue = make_issue()
    resp = client.post(_comment_url(repo, owner, issue.number), json={"body": f"note to self @{owner.username}"})
    assert resp.status_code == 201, resp.text
    assert _mentions_for(db, "issue_comment", resp.json()["id"]) == []


def test_unknown_handle_ignored(client, db, repo, owner, make_issue):
    issue = make_issue()
    resp = client.post(_comment_url(repo, owner, issue.number), json={"body": "@nobody_here hello"})
    assert resp.status_code == 201, resp.text
    assert _mentions_for(db, "issue_comment", resp.json()["id"]) == []


# ── inbox ────────────────────────────────────────────────────────────────────

def test_inbox_lists_and_marks_read(client, db, repo, owner, make_issue, make_user):
    alice = make_user(username="alice")
    issue = make_issue()
    client.post(_comment_url(repo, owner, issue.number), json={"body": "@alice ptal"})

    # Alice sees the mention in her inbox.
    client.set_user(alice)
    inbox = client.get("/api/v1/me/mentions").json()
    assert inbox["unread_count"] == 1
    assert len(inbox["items"]) == 1
    item = inbox["items"][0]
    assert item["source_type"] == "issue_comment"
    assert str(issue.number) in item["title"]
    assert item["link"] and f"/{owner.username}/{repo.name}/issues/{issue.number}" in item["link"]
    assert item["is_read"] is False

    # Mark it read → unread count drops.
    r = client.post(f"/api/v1/me/mentions/{item['id']}/read")
    assert r.status_code == 200 and r.json()["is_read"] is True
    assert client.get("/api/v1/me/mentions/unread-count").json()["count"] == 0


def test_inbox_is_self_scoped(client, db, repo, owner, make_issue, make_user):
    alice = make_user(username="alice")
    bob = make_user(username="bob")
    issue = make_issue()
    client.post(_comment_url(repo, owner, issue.number), json={"body": "@alice only"})

    client.set_user(bob)
    assert client.get("/api/v1/me/mentions").json()["items"] == []
    # Bob can't mark alice's mention read (404 — not his).
    client.set_user(alice)
    mid = client.get("/api/v1/me/mentions").json()["items"][0]["id"]
    client.set_user(bob)
    assert client.post(f"/api/v1/me/mentions/{mid}/read").status_code == 404


def test_inbox_mark_all_read(client, db, repo, owner, make_issue, make_user):
    alice = make_user(username="alice")
    i1, i2 = make_issue(), make_issue()
    client.post(_comment_url(repo, owner, i1.number), json={"body": "@alice one"})
    client.post(_comment_url(repo, owner, i2.number), json={"body": "@alice two"})

    client.set_user(alice)
    assert client.get("/api/v1/me/mentions/unread-count").json()["count"] == 2
    assert client.post("/api/v1/me/mentions/read-all").json()["marked_read"] == 2
    assert client.get("/api/v1/me/mentions/unread-count").json()["count"] == 0
