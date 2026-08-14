"""Lock hand-off UX — who holds it / request to edit / hand off (atlas #601).

DB-backed lock + handoff + gates are asserted deterministically; the "request to edit" queue is
Redis-backed (fail-safe), so its contents are only asserted when Redis actually surfaces them.
"""
from __future__ import annotations


def _doc(owner, repo, doc):
    return f"/api/v1/repos/{owner.username}/{repo.name}/documents/{doc.id}"


def test_lock_status_request_and_handoff(client, owner, repo, make_spec_doc, make_user):
    doc = make_spec_doc()
    other = make_user(username="collab_a")

    # owner takes the lock
    assert client.post(f"{_doc(owner, repo, doc)}/lock", json={"reason": "drafting"}).status_code == 200

    st = client.get(f"{_doc(owner, repo, doc)}/lock").json()
    assert st["is_locked"] is True and st["is_holder"] is True
    assert st["locked_by_username"] == owner.username and isinstance(st["requests"], list)

    # a collaborator asks for the lock
    client.set_user(other)
    assert client.post(f"{_doc(owner, repo, doc)}/lock/request").status_code == 200
    # holder sees the queue (only when Redis is present; fail-safe → empty)
    client.set_user(owner)
    q = client.get(f"{_doc(owner, repo, doc)}/lock").json()["requests"]
    if q:
        assert str(other.id) in [r["user_id"] for r in q]

    # owner hands the lock to the collaborator
    ho = client.post(f"{_doc(owner, repo, doc)}/lock/handoff", json={"username": other.username})
    assert ho.status_code == 200 and ho.json()["locked_by"] == other.username

    after = client.get(f"{_doc(owner, repo, doc)}/lock").json()
    assert after["is_locked"] is True
    assert after["locked_by_username"] == other.username and after["is_holder"] is False  # owner no longer holds


def test_request_when_not_locked_409(client, owner, repo, make_spec_doc, make_user):
    doc = make_spec_doc()
    other = make_user(username="collab_b")
    client.set_user(other)
    assert client.post(f"{_doc(owner, repo, doc)}/lock/request").status_code == 409


def test_handoff_only_by_holder(client, owner, repo, make_spec_doc, make_user):
    doc = make_spec_doc()
    other = make_user(username="collab_c")
    assert client.post(f"{_doc(owner, repo, doc)}/lock", json={"reason": "x"}).status_code == 200
    # a non-holder cannot hand off
    client.set_user(other)
    r = client.post(f"{_doc(owner, repo, doc)}/lock/handoff", json={"username": other.username})
    assert r.status_code == 403
