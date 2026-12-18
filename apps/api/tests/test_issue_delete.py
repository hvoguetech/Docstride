"""Deleting an issue (DELETE /repos/{owner}/{repo}/issues/{number}): owners/admins or the issue's creator;
comments, history and subscribers go with it; sub-issues stay (detached).

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from app.models.issue import Issue
from app.services import issue_subscribers


def _url(repo, n):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{n}"


def test_owner_deletes_an_issue(client, db, repo, owner, make_issue):
    a = make_issue()
    issue_subscribers.subscribe(db, a, owner, "manual")
    db.flush()
    assert client.delete(_url(repo, a.number)).status_code == 204
    db.expire_all()
    assert db.query(Issue).filter(Issue.id == a.id).first() is None
    assert client.get(_url(repo, a.number)).status_code == 404


def test_sub_issues_survive(client, db, repo, make_issue):
    parent, child = make_issue(), make_issue()
    r = client.post(_url(repo, child.number) + "/links", json={"target_issue_number": parent.number, "type": "parent"})
    assert r.status_code in (200, 201), r.text
    assert client.delete(_url(repo, parent.number)).status_code == 204
    db.expire_all()
    assert db.query(Issue).filter(Issue.id == child.id).first() is not None


def test_someone_else_cannot_delete(client, repo, make_issue, make_user):
    a = make_issue()
    client.set_user(make_user())
    r = client.delete(_url(repo, a.number))
    assert r.status_code == 403


def test_unknown_issue_is_404(client, repo):
    assert client.delete(_url(repo, 999999)).status_code == 404
