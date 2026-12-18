"""Comment replies, reactions and delete (api/comment_actions.py, POST …/comments with parent_id).

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations


def _c(repo, n):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{n}/comments"


def test_reply_and_reply_to_reply_join_the_thread(client, repo, make_issue):
    a = make_issue()
    top = client.post(_c(repo, a.number), json={"body": "top"}).json()
    r1 = client.post(_c(repo, a.number), json={"body": "reply", "parent_id": top["id"]})
    assert r1.status_code == 201 and r1.json()["parent_id"] == top["id"]
    r2 = client.post(_c(repo, a.number), json={"body": "reply 2", "parent_id": r1.json()["id"]}).json()
    assert r2["parent_id"] == top["id"]          # one level deep
    listed = client.get(_c(repo, a.number)).json()
    by_id = {c["id"]: c["parent_id"] for c in listed}
    assert by_id == {top["id"]: None, r1.json()["id"]: top["id"], r2["id"]: top["id"]}


def test_reply_to_a_comment_on_another_issue_is_404(client, repo, make_issue):
    a, b = make_issue(), make_issue()
    other = client.post(_c(repo, b.number), json={"body": "x"}).json()
    assert client.post(_c(repo, a.number), json={"body": "y", "parent_id": other["id"]}).status_code == 404


def test_react_and_unreact(client, repo, make_issue):
    a = make_issue()
    c = client.post(_c(repo, a.number), json={"body": "hi"}).json()
    r = client.post(f"{_c(repo, a.number)}/{c['id']}/reactions", json={"emoji": "👍"}).json()
    assert r["reactions"][0]["emoji"] == "👍" and r["reactions"][0]["mine"] and r["reactions"][0]["count"] == 1
    assert [x for x in client.get(_c(repo, a.number)).json() if x["id"] == c["id"]][0]["reactions"][0]["count"] == 1
    r = client.post(f"{_c(repo, a.number)}/{c['id']}/reactions", json={"emoji": "👍"}).json()
    assert r["reactions"] == []
    assert client.post(f"{_c(repo, a.number)}/{c['id']}/reactions", json={"emoji": "ok"}).status_code == 422


def test_delete_takes_its_replies(client, repo, make_issue):
    a = make_issue()
    top = client.post(_c(repo, a.number), json={"body": "top"}).json()
    client.post(_c(repo, a.number), json={"body": "reply", "parent_id": top["id"]})
    keep = client.post(_c(repo, a.number), json={"body": "other"}).json()
    assert client.delete(f"{_c(repo, a.number)}/{top['id']}").status_code == 204
    assert [c["id"] for c in client.get(_c(repo, a.number)).json()] == [keep["id"]]


def test_only_author_or_admin_can_delete(client, repo, make_issue, make_user):
    a = make_issue()
    c = client.post(_c(repo, a.number), json={"body": "mine"}).json()
    client.set_user(make_user())
    assert client.delete(f"{_c(repo, a.number)}/{c['id']}").status_code == 403


def test_unknown_comment_is_404(client, repo, make_issue):
    a = make_issue()
    assert client.delete(f"{_c(repo, a.number)}/00000000-0000-0000-0000-000000000000").status_code == 404
