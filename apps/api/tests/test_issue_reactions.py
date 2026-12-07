"""Emoji reactions on an issue: react, react again to remove, and see who reacted.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations


def _url(repo, issue):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{issue.number}/reactions"


def test_react_and_unreact(client, repo, make_issue, owner):
    issue = make_issue()
    r = client.post(_url(repo, issue), json={"emoji": "👍"})
    assert r.status_code == 200, r.text
    assert r.json()["reactions"] == [{"emoji": "👍", "count": 1, "mine": True, "users": [owner.username]}]
    r = client.post(_url(repo, issue), json={"emoji": "👍"})
    assert r.json()["reactions"] == []


def test_counts_people_and_mine(client, repo, make_issue, make_user, owner):
    issue = make_issue()
    client.post(_url(repo, issue), json={"emoji": "🎉"})
    bob = make_user()
    client.set_user(bob)
    client.post(_url(repo, issue), json={"emoji": "🎉"})
    client.post(_url(repo, issue), json={"emoji": "❤️"})
    got = {x["emoji"]: x for x in client.get(_url(repo, issue)).json()["reactions"]}
    assert got["🎉"]["count"] == 2 and set(got["🎉"]["users"]) == {owner.username, bob.username}
    assert got["❤️"]["mine"] is True
    client.set_user(owner)
    got = {x["emoji"]: x for x in client.get(_url(repo, issue)).json()["reactions"]}
    assert got["❤️"]["mine"] is False


def test_text_is_not_an_emoji(client, repo, make_issue):
    issue = make_issue()
    assert client.post(_url(repo, issue), json={"emoji": "ok"}).status_code == 422
