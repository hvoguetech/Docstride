"""Server-side "last visited" per user per issue — the baseline for the issue page's
"what changed since you last viewed" banner (follows the user across browsers/devices).

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from datetime import datetime

from app.models.issue_view import IssueView


def _url(owner, repo, issue) -> str:
    return f"/api/v1/repos/{owner.username}/{repo.name}/issues/{issue.number}/view"


def test_first_visit_has_no_previous_then_returns_the_last_one(client, owner, repo, make_issue, db):
    issue = make_issue()
    r1 = client.post(_url(owner, repo, issue))
    assert r1.status_code == 200, r1.text
    assert r1.json()["previous_viewed_at"] is None
    first = r1.json()["viewed_at"]

    r2 = client.post(_url(owner, repo, issue))
    assert r2.status_code == 200, r2.text
    assert r2.json()["previous_viewed_at"] == first
    assert datetime.fromisoformat(r2.json()["viewed_at"]) >= datetime.fromisoformat(first)
    assert db.query(IssueView).filter(IssueView.issue_id == issue.id).count() == 1   # upsert, not append


def test_views_are_per_user(client, owner, repo, make_issue, make_user, db):
    issue = make_issue()
    assert client.post(_url(owner, repo, issue)).json()["previous_viewed_at"] is None
    other = make_user()
    client.set_user(other)
    # Someone else's visit doesn't count as this user's.
    assert client.post(_url(owner, repo, issue)).json()["previous_viewed_at"] is None
    assert db.query(IssueView).filter(IssueView.issue_id == issue.id).count() == 2


def test_unknown_issue_404(client, owner, repo):
    r = client.post(f"/api/v1/repos/{owner.username}/{repo.name}/issues/999999/view")
    assert r.status_code == 404
