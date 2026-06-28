"""Linked-commit API: the agent-facing issue↔commit linking path.

Mirrors test_linked_prs — covers optional issue_id, the activity event, the mismatch
guard, and idempotent upsert.
"""

import uuid

from app.models.issue_event import IssueEvent
from app.models.linked_commit import LinkedCommit


def _url(repo, owner, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}/commits"


def test_link_commit_without_issue_id(client, db, repo, owner, make_issue):
    """The agent path: link by number only, no issue_id in the body."""
    issue = make_issue()
    resp = client.post(_url(repo, owner, issue.number), json={
        "commit_sha": "abc1234def5678",
        "message": "Implement the thing",
        "author": "marut",
        "branch": "feat/thing",
    })
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["issue_id"] == str(issue.id)
    assert body["commit_sha"] == "abc1234def5678"

    row = db.query(LinkedCommit).filter(
        LinkedCommit.commit_sha == "abc1234def5678").first()
    assert row is not None and row.issue_id == issue.id


def test_link_commit_records_activity_event(client, db, repo, owner, make_issue):
    issue = make_issue()
    client.post(_url(repo, owner, issue.number), json={
        "commit_sha": "deadbeef1234",
        "message": "Fix",
    })
    ev = db.query(IssueEvent).filter(
        IssueEvent.issue_id == issue.id,
        IssueEvent.event_type == "commit_linked",
    ).first()
    assert ev is not None
    assert ev.payload["new_value"] == "deadbeef1234"


def test_link_commit_mismatched_issue_id_rejected(client, repo, owner, make_issue):
    issue = make_issue()
    resp = client.post(_url(repo, owner, issue.number), json={
        "issue_id": str(uuid.uuid4()),  # not this issue
        "commit_sha": "feedface999",
    })
    assert resp.status_code == 400


def test_link_commit_is_idempotent(client, db, repo, owner, make_issue):
    """Re-linking the same sha updates in place (200) — no dup row, no second event."""
    issue = make_issue()
    base = _url(repo, owner, issue.number)
    r1 = client.post(base, json={"commit_sha": "cafe1234", "message": "first",
                                 "pr_number": 3})
    assert r1.status_code == 201, r1.text

    r2 = client.post(base, json={"commit_sha": "cafe1234", "message": "amended",
                                 "pr_number": 7})
    assert r2.status_code == 200, r2.text
    assert r2.json()["id"] == r1.json()["id"]
    assert r2.json()["message"] == "amended"
    assert r2.json()["pr_number"] == 7

    rows = db.query(LinkedCommit).filter(
        LinkedCommit.issue_id == issue.id,
        LinkedCommit.commit_sha == "cafe1234").all()
    assert len(rows) == 1

    events = db.query(IssueEvent).filter(
        IssueEvent.issue_id == issue.id,
        IssueEvent.event_type == "commit_linked").all()
    assert len(events) == 1


def test_list_linked_commits(client, repo, owner, make_issue):
    issue = make_issue()
    base = _url(repo, owner, issue.number)
    client.post(base, json={"commit_sha": "1111aaa", "message": "one"})
    client.post(base, json={"commit_sha": "2222bbb", "message": "two"})
    resp = client.get(base)
    assert resp.status_code == 200
    shas = {c["commit_sha"] for c in resp.json()}
    assert {"1111aaa", "2222bbb"} <= shas


def test_unlink_commit(client, db, repo, owner, make_issue):
    issue = make_issue()
    base = _url(repo, owner, issue.number)
    created = client.post(base, json={"commit_sha": "3333ccc"}).json()
    resp = client.delete(f"{base}/{created['id']}")
    assert resp.status_code == 204
    assert db.query(LinkedCommit).filter(
        LinkedCommit.id == created["id"]).first() is None
