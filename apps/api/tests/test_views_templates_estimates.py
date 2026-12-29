"""Saved views, issue templates, and issue due dates / estimates."""

from __future__ import annotations

import pytest

from app.api import favorites, issues
from app.core.access import ensure_repo_access
from app.models.issue import Label
from app.models.repository import Repository, RepositoryVisibility
from app.models.user_favorite import UserFavorite

API = "/api/v1"


@pytest.fixture
def world(db, client, owner, repo, make_user):
    other = make_user()
    base = f"{API}/repos/{owner.username}/{repo.name}"
    return type("W", (), dict(db=db, c=client, owner=owner, other=other, repo=repo, base=base,
                              be=staticmethod(client.set_user)))


# ── Due dates and estimates ──

def test_create_with_due_date_and_estimate(world):
    r = world.c.post(f"{world.base}/issues", json={"title": "A", "due_date": "2027-01-15", "estimate": 5})
    assert r.status_code == 201, r.text
    assert (r.json()["due_date"], r.json()["estimate"]) == ("2027-01-15", 5)


def test_both_are_optional(world):
    body = world.c.post(f"{world.base}/issues", json={"title": "A"}).json()
    assert body["due_date"] is None and body["estimate"] is None


def test_update_then_clear(world):
    n = world.c.post(f"{world.base}/issues", json={"title": "A"}).json()["number"]
    url = f"{world.base}/issues/{n}"
    r = world.c.patch(url, json={"due_date": "2027-02-01", "estimate": 8})
    assert (r.json()["due_date"], r.json()["estimate"]) == ("2027-02-01", 8)
    r = world.c.patch(url, json={"due_date": None, "estimate": None})
    assert r.json()["due_date"] is None and r.json()["estimate"] is None


def test_other_edits_leave_them_alone(world):
    n = world.c.post(f"{world.base}/issues", json={"title": "A", "due_date": "2027-01-15", "estimate": 3}).json()["number"]
    r = world.c.patch(f"{world.base}/issues/{n}", json={"title": "B"})
    assert (r.json()["due_date"], r.json()["estimate"]) == ("2027-01-15", 3)


@pytest.mark.parametrize("payload", [{"estimate": -1}, {"estimate": 101}, {"due_date": "soon"}])
def test_bad_values_are_refused(world, payload):
    assert world.c.post(f"{world.base}/issues", json={"title": "A", **payload}).status_code == 422


def test_changes_are_recorded(world):
    from app.models.issue_event import IssueEvent
    n = world.c.post(f"{world.base}/issues", json={"title": "A"}).json()["number"]
    world.c.patch(f"{world.base}/issues/{n}", json={"due_date": "2027-02-01", "estimate": 2})
    kinds = {e.event_type for e in world.db.query(IssueEvent).filter(IssueEvent.repository_id == world.repo.id)}
    assert {"due_date_changed", "estimate_changed"} <= kinds


@pytest.mark.parametrize("term", ["{n}", "#{n}", "DP-{n}"])
def test_search_finds_by_number(world, make_issue, term):
    i = make_issue()
    r = world.c.get(f"{world.base}/issues", params={"search": term.format(n=i.number)})
    assert i.number in [x["number"] for x in r.json()["issues"]]


@pytest.mark.parametrize("field,first,second", [("due_date", "2027-01-15", "2027-02-01"), ("estimate", 3, 8)])
def test_a_change_can_be_undone(world, field, first, second):
    from app.models.issue_event import IssueEvent
    from app.services import agent_changes
    n = world.c.post(f"{world.base}/issues", json={"title": "A", field: first}).json()["number"]
    url = f"{world.base}/issues/{n}"
    world.c.patch(url, json={field: second})
    ev = (world.db.query(IssueEvent).filter(IssueEvent.repository_id == world.repo.id,
                                            IssueEvent.event_type == f"{field}_changed").one())
    assert agent_changes.undoable(ev)
    agent_changes.undo(world.db, str(ev.id), world.owner)
    assert world.c.get(url).json()[field] == first


# ── Templates ──

def test_template_create_list_update_delete(world):
    url = f"{world.base}/issue-templates"
    t = world.c.post(url, json={"name": " Bug report ", "body": "## Steps", "type": "bug",
                                "priority": "urgent", "estimate": 2})
    assert t.status_code == 201, t.text
    t = t.json()
    assert (t["name"], t["type"], t["priority"], t["estimate"]) == ("Bug report", "bug", "critical", 2)
    assert [x["id"] for x in world.c.get(url).json()["templates"]] == [t["id"]]
    r = world.c.patch(f"{url}/{t['id']}", json={"name": "Bug", "type": "bug"})
    assert r.json()["name"] == "Bug" and r.json()["body"] == ""
    assert world.c.delete(f"{url}/{t['id']}").status_code == 204
    assert world.c.get(url).json()["templates"] == []


def test_template_names_are_unique_per_project(world):
    url = f"{world.base}/issue-templates"
    assert world.c.post(url, json={"name": "Bug"}).status_code == 201
    assert world.c.post(url, json={"name": "bug"}).status_code == 409


@pytest.mark.parametrize("payload", [{"name": "  "}, {"name": "x", "type": "nope"}, {"name": "x", "estimate": 500}])
def test_template_validation(world, payload):
    assert world.c.post(f"{world.base}/issue-templates", json=payload).status_code == 422


def test_template_keeps_only_this_projects_labels(world):
    mine = Label(repository_id=world.repo.id, name="mine", color="#000000")
    other_repo = Repository(owner_id=world.owner.id, name="other-" + world.repo.name[-8:], visibility=RepositoryVisibility.PRIVATE)
    world.db.add(other_repo)
    world.db.flush()
    theirs = Label(repository_id=other_repo.id, name="theirs", color="#000000")
    world.db.add_all([mine, theirs])
    world.db.flush()
    r = world.c.post(f"{world.base}/issue-templates", json={"name": "x", "label_ids": [str(mine.id), str(theirs.id)]})
    assert r.json()["label_ids"] == [str(mine.id)]


def test_outsider_cannot_read_or_write_templates(world, monkeypatch):
    monkeypatch.setattr(issues, "ensure_repo_access", ensure_repo_access)   # the real check
    world.be(world.other)
    assert world.c.get(f"{world.base}/issue-templates").status_code == 403
    assert world.c.post(f"{world.base}/issue-templates", json={"name": "x"}).status_code == 403


# ── Saved views ──

def _view(world, **kw):
    r = world.c.post(f"{world.base}/views", json={"name": "My open bugs", "filters": {"type": "bug", "involvement": "assigned"}, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_view_round_trip(world):
    v = _view(world)
    assert v["mine"] and not v["shared"]
    assert v["filters"]["type"] == "bug" and v["filters"]["state"] == "open"
    r = world.c.patch(f"{world.base}/views/{v['id']}", json={"name": "Bugs", "shared": True})
    assert (r.json()["name"], r.json()["shared"], r.json()["filters"]["type"]) == ("Bugs", True, "bug")
    assert world.c.delete(f"{world.base}/views/{v['id']}").status_code == 204
    assert world.c.get(f"{world.base}/views").json()["views"] == []


@pytest.mark.parametrize("payload", [{"name": " "}, {"name": "x", "filters": {"state": "nope"}},
                                     {"name": "x", "filters": {"surprise": 1}}])
def test_view_validation(world, payload):
    assert world.c.post(f"{world.base}/views", json=payload).status_code == 422


def test_private_views_are_hidden_and_shared_ones_read_only(world):
    private = _view(world, name="private")
    shared = _view(world, name="shared", shared=True)
    world.be(world.other)
    listed = world.c.get(f"{world.base}/views").json()["views"]
    assert [(v["name"], v["mine"]) for v in listed] == [("shared", False)]
    assert world.c.patch(f"{world.base}/views/{shared['id']}", json={"name": "x"}).status_code == 403
    assert world.c.delete(f"{world.base}/views/{private['id']}").status_code == 404


def test_star_a_view_and_unsharing_removes_it_for_others(world, monkeypatch):
    v = _view(world, shared=True)
    body = {"kind": "view", "owner": world.owner.username, "repo": world.repo.name, "view_id": v["id"]}
    monkeypatch.setattr(favorites, "ensure_repo_access", lambda *a, **k: None)
    assert world.c.post(f"{API}/favorites", json=body).status_code == 201
    world.be(world.other)
    r = world.c.post(f"{API}/favorites", json=body)
    assert r.status_code == 201 and r.json()["view"]["name"] == "My open bugs"
    assert world.c.post(f"{API}/favorites", json=body).json()["id"] == r.json()["id"]   # starring twice
    world.be(world.owner)
    world.c.patch(f"{world.base}/views/{v['id']}", json={"shared": False})
    left = world.db.query(UserFavorite).filter(UserFavorite.view_id == v["id"]).all()
    assert [f.user_id for f in left] == [world.owner.id]


def test_cannot_star_someone_elses_private_view(world):
    v = _view(world)
    world.be(world.other)
    r = world.c.post(f"{API}/favorites", json={"kind": "view", "owner": world.owner.username,
                                               "repo": world.repo.name, "view_id": v["id"]})
    assert r.status_code == 404
