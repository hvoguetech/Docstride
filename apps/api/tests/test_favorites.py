"""Favourites (api/favorites.py): star issues and projects, list them in your order, reorder, un-star;
personal to each person, and only ones you can still open are listed.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

URL = "/api/v1/favorites"


def _issue_body(repo, issue):
    return {"kind": "issue", "owner": repo.owner.username, "repo": repo.name, "number": issue.number}


def _repo_body(repo):
    return {"kind": "repository", "owner": repo.owner.username, "repo": repo.name}


def test_star_list_and_unstar(client, repo, make_issue):
    a, b = make_issue(), make_issue()
    assert client.post(URL, json=_issue_body(repo, a)).status_code == 201
    assert client.post(URL, json=_repo_body(repo)).status_code == 201
    assert client.post(URL, json=_issue_body(repo, b)).status_code == 201
    favs = client.get(URL).json()["favorites"]
    assert [f["kind"] for f in favs] == ["issue", "repository", "issue"]
    assert favs[0]["issue"]["number"] == a.number and favs[0]["issue"]["title"] == a.title
    assert favs[0]["issue"]["status"] == "open"
    assert favs[1]["repository"]["name"] == repo.name
    r = client.delete(f"{URL}/{favs[0]['id']}")
    assert r.status_code == 204
    assert [f.get("issue", {}).get("number") for f in client.get(URL).json()["favorites"]] == [None, b.number]


def test_starring_twice_is_a_no_op(client, repo, make_issue):
    a = make_issue()
    first = client.post(URL, json=_issue_body(repo, a)).json()
    again = client.post(URL, json=_issue_body(repo, a)).json()
    assert first["id"] == again["id"]
    assert len(client.get(URL).json()["favorites"]) == 1


def test_two_issues_from_one_project_and_the_project(client, repo, make_issue):
    a, b = make_issue(), make_issue()
    for body in (_issue_body(repo, a), _issue_body(repo, b), _repo_body(repo), _repo_body(repo)):
        assert client.post(URL, json=body).status_code == 201
    assert len(client.get(URL).json()["favorites"]) == 3


def test_reorder(client, repo, make_issue):
    a, b = make_issue(), make_issue()
    ids = [client.post(URL, json=body).json()["id"] for body in (_issue_body(repo, a), _repo_body(repo), _issue_body(repo, b))]
    assert client.put(f"{URL}/order", json={"ids": [ids[2], ids[0], ids[1]]}).status_code == 200
    assert [f["id"] for f in client.get(URL).json()["favorites"]] == [ids[2], ids[0], ids[1]]


def test_favourites_are_personal(client, repo, make_issue, make_user):
    a = make_issue()
    fid = client.post(URL, json=_issue_body(repo, a)).json()["id"]
    client.set_user(make_user())
    assert client.get(URL).json()["favorites"] == []
    assert client.delete(f"{URL}/{fid}").status_code == 404


def test_bad_kind_and_missing_issue(client, repo):
    assert client.post(URL, json={"kind": "doc", "owner": repo.owner.username, "repo": repo.name}).status_code == 422
    assert client.post(URL, json={"kind": "issue", "owner": repo.owner.username, "repo": repo.name,
                                  "number": 999999}).status_code == 404
