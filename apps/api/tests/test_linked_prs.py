"""Linked-PR API: the agent-facing issue-level PR attachment path.

Covers the optional issue_id (agents hold only a number), the activity event the
link emits, and the mismatch guard.
"""

import uuid

from app.models.issue_event import IssueEvent
from app.models.linked_pr import LinkedPullRequest


def _url(repo, owner, number):
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{number}/prs"


def test_link_pr_without_issue_id(client, db, repo, owner, make_issue):
    """The agent path: link by number only, no issue_id in the body."""
    issue = make_issue()
    resp = client.post(_url(repo, owner, issue.number), json={
        "github_pr_number": 42,
        "github_pr_url": "https://github.com/x/y/pull/42",
        "title": "Implement the thing",
        "state": "open",
        "branch": "feat/thing",
    })
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["issue_id"] == str(issue.id)
    assert body["github_pr_number"] == 42

    # row persisted, bound to the resolved issue
    pr = db.query(LinkedPullRequest).filter(
        LinkedPullRequest.github_pr_number == 42).first()
    assert pr is not None and pr.issue_id == issue.id


def test_link_pr_records_activity_event(client, db, repo, owner, make_issue):
    issue = make_issue()
    client.post(_url(repo, owner, issue.number), json={
        "github_pr_number": 7,
        "github_pr_url": "https://github.com/x/y/pull/7",
        "title": "Fix",
    })
    ev = db.query(IssueEvent).filter(
        IssueEvent.issue_id == issue.id,
        IssueEvent.event_type == "pr_linked",
    ).first()
    assert ev is not None
    assert ev.payload["new_value"] == "https://github.com/x/y/pull/7"


def test_link_pr_mismatched_issue_id_rejected(client, repo, owner, make_issue):
    issue = make_issue()
    resp = client.post(_url(repo, owner, issue.number), json={
        "issue_id": str(uuid.uuid4()),  # not this issue
        "github_pr_number": 1,
        "github_pr_url": "https://github.com/x/y/pull/1",
        "title": "Nope",
    })
    assert resp.status_code == 400


def test_link_pr_matching_issue_id_ok(client, repo, owner, make_issue):
    issue = make_issue()
    resp = client.post(_url(repo, owner, issue.number), json={
        "issue_id": str(issue.id),
        "github_pr_number": 2,
        "github_pr_url": "https://github.com/x/y/pull/2",
        "title": "Yep",
    })
    assert resp.status_code == 201, resp.text


def test_link_pr_is_idempotent(client, db, repo, owner, make_issue):
    """Re-linking the same PR updates in place (200) — no duplicate row, no second event."""
    issue = make_issue()
    base = _url(repo, owner, issue.number)
    r1 = client.post(base, json={"github_pr_number": 5,
                                 "github_pr_url": "https://github.com/x/y/pull/5",
                                 "title": "First", "state": "open"})
    assert r1.status_code == 201, r1.text

    r2 = client.post(base, json={"github_pr_number": 5,
                                 "github_pr_url": "https://github.com/x/y/pull/5",
                                 "title": "Updated title", "state": "merged"})
    assert r2.status_code == 200, r2.text
    assert r2.json()["id"] == r1.json()["id"]            # same row
    assert r2.json()["title"] == "Updated title"          # refreshed
    assert r2.json()["state"] == "merged"

    rows = db.query(LinkedPullRequest).filter(
        LinkedPullRequest.issue_id == issue.id,
        LinkedPullRequest.github_pr_number == 5).all()
    assert len(rows) == 1                                  # not duplicated

    events = db.query(IssueEvent).filter(
        IssueEvent.issue_id == issue.id,
        IssueEvent.event_type == "pr_linked").all()
    assert len(events) == 1                                # event only on first link


def test_list_linked_prs(client, repo, owner, make_issue):
    issue = make_issue()
    base = _url(repo, owner, issue.number)
    client.post(base, json={"github_pr_number": 9,
                            "github_pr_url": "https://github.com/x/y/pull/9",
                            "title": "Nine"})
    resp = client.get(base)
    assert resp.status_code == 200
    nums = [p["github_pr_number"] for p in resp.json()]
    assert 9 in nums
