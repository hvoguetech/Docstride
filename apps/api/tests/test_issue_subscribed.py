"""The Issues page's "Subscribed" tab (api/issue_subscribed.py): the numbers of the issues in a repository
the current user is subscribed to — their own list only.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from app.services import issue_subscribers


def _url(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/subscribed-issues"


def test_lists_only_my_subscriptions(client, db, repo, owner, make_issue, make_user):
    a, b, c = make_issue(), make_issue(), make_issue()
    other = make_user()
    issue_subscribers.subscribe(db, a, owner, "manual")
    issue_subscribers.subscribe(db, c, owner, "commenter")
    issue_subscribers.subscribe(db, b, other, "manual")
    db.flush()
    nums = client.get(_url(repo)).json()["numbers"]
    assert a.number in nums and c.number in nums and b.number not in nums
    client.set_user(other)
    nums = client.get(_url(repo)).json()["numbers"]
    assert b.number in nums and a.number not in nums


def test_unsubscribing_removes_it(client, db, repo, owner, make_issue):
    a = make_issue()
    issue_subscribers.subscribe(db, a, owner, "manual")
    db.flush()
    assert a.number in client.get(_url(repo)).json()["numbers"]
    issue_subscribers.unsubscribe(db, a, owner.id)
    db.flush()
    assert a.number not in client.get(_url(repo)).json()["numbers"]


def test_unknown_repository_is_404(client, repo):
    assert client.get(f"/api/v1/repos/{repo.owner.username}/no-such-repo/subscribed-issues").status_code == 404
