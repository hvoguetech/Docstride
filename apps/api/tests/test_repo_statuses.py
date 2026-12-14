"""Repository statuses: per-repository issue statuses and board columns.

Six statuses are predefined (To do, In progress, Waiting, Blocked, Dev done, Closed): they can't be renamed,
recoloured or deleted, To do and Closed can't be hidden, To do stays first and Closed last. The workspace owner
or an admin adds custom statuses before Closed. Anyone who can open an issue changes its status; Closed closes
it and any other status reopens it. Hidden statuses aren't offered to people.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.issue import IssueState
from app.models.issue_event import IssueEvent


@pytest.fixture()
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _url(repo, tail=""):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/statuses{tail}"


def _iss(repo, issue):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{issue.number}"


def _keys(payload):
    return [s["key"] for s in payload["statuses"]]


def _roles(monkeypatch, user, roles):
    import app.rbac.enforcer as enf
    monkeypatch.setattr(enf, "get_user_roles",
                        lambda username, slug: list(roles) if username == user.username else [])


def test_predefined_statuses_are_created_on_first_read(client, ws_repo):
    r = client.get(_url(ws_repo))
    assert r.status_code == 200, r.text
    body = r.json()
    assert _keys(body) == ["open", "in_progress", "waiting", "blocked", "dev_done", "closed"]
    assert [s["label"] for s in body["statuses"]][0] == "To do"
    assert all(s["predefined"] for s in body["statuses"])
    assert body["can_manage"] is True   # the workspace owner
    assert client.get(_url(ws_repo)).json()["statuses"] == body["statuses"]   # no duplicates


def test_custom_status_goes_before_closed_and_counts_issues(client, ws_repo, make_issue):
    r = client.post(_url(ws_repo), json={"label": "In review", "color": "teal"})
    assert r.status_code == 201, r.text
    keys = _keys(r.json())
    assert keys[-2:] == ["in_review", "closed"]
    issue = make_issue()
    assert client.patch(_iss(ws_repo, issue), json={"status": "in_review"}).status_code == 200
    counts = {s["key"]: s["issue_count"] for s in client.get(_url(ws_repo)).json()["statuses"]}
    assert counts["in_review"] == 1


def test_duplicate_names_and_bad_colours_are_refused(client, ws_repo):
    assert client.post(_url(ws_repo), json={"label": "blocked"}).status_code == 409
    assert client.post(_url(ws_repo), json={"label": "QA", "color": "neon"}).status_code == 422
    assert client.post(_url(ws_repo), json={"label": "QA"}).status_code == 201
    assert client.post(_url(ws_repo), json={"label": " qa "}).status_code == 409


def test_predefined_statuses_cannot_be_renamed_recoloured_or_deleted(client, ws_repo):
    client.get(_url(ws_repo))
    assert client.patch(_url(ws_repo, "/blocked"), json={"label": "Stuck"}).status_code == 409
    assert client.patch(_url(ws_repo, "/blocked"), json={"color": "green"}).status_code == 409
    assert client.delete(_url(ws_repo, "/blocked")).status_code == 409


def test_todo_and_closed_cannot_be_hidden_but_others_can(client, ws_repo):
    client.get(_url(ws_repo))
    assert client.patch(_url(ws_repo, "/open"), json={"hidden": True}).status_code == 409
    assert client.patch(_url(ws_repo, "/closed"), json={"hidden": True}).status_code == 409
    r = client.patch(_url(ws_repo, "/waiting"), json={"hidden": True})
    assert r.status_code == 200
    assert next(s for s in r.json()["statuses"] if s["key"] == "waiting")["hidden"] is True


def test_custom_status_can_be_renamed_and_recoloured(client, ws_repo):
    client.post(_url(ws_repo), json={"label": "QA"})
    r = client.patch(_url(ws_repo, "/qa"), json={"label": "Testing", "color": "pink"})
    assert r.status_code == 200, r.text
    s = next(s for s in r.json()["statuses"] if s["key"] == "qa")
    assert (s["label"], s["color"]) == ("Testing", "pink")


def test_reorder_keeps_todo_first_and_closed_last(client, ws_repo):
    keys = _keys(client.post(_url(ws_repo), json={"label": "QA"}).json())
    new = ["open", "qa", "blocked", "in_progress", "waiting", "dev_done", "closed"]
    r = client.put(_url(ws_repo, "/order"), json={"keys": new})
    assert r.status_code == 200, r.text
    assert _keys(r.json()) == new
    bad = ["qa"] + [k for k in keys if k != "qa"]
    assert client.put(_url(ws_repo, "/order"), json={"keys": bad}).status_code == 409
    assert client.put(_url(ws_repo, "/order"), json={"keys": new[:-1]}).status_code == 422


def test_deleting_a_status_in_use_needs_a_target(client, ws_repo, make_issue, db):
    client.post(_url(ws_repo), json={"label": "QA"})
    issue = make_issue()
    client.patch(_iss(ws_repo, issue), json={"status": "qa"})
    assert client.delete(_url(ws_repo, "/qa")).status_code == 409
    r = client.delete(_url(ws_repo, "/qa"), params={"move_to": "blocked"})
    assert r.status_code == 200, r.text
    assert r.json()["moved"] == 1 and "qa" not in _keys(r.json())
    db.refresh(issue)
    assert issue.status == "blocked"


def test_unused_custom_status_deletes_without_a_target(client, ws_repo):
    client.post(_url(ws_repo), json={"label": "QA"})
    assert client.delete(_url(ws_repo, "/qa")).status_code == 200


@pytest.mark.parametrize("roles,allowed", [(["admin"], True), (["owner"], True), (["user"], False),
                                           (["customer"], False), ([], False)])
def test_only_owner_or_admin_manage(client, make_user, ws_repo, monkeypatch, roles, allowed):
    member = make_user()
    _roles(monkeypatch, member, roles)
    client.set_user(member)
    r = client.post(_url(ws_repo), json={"label": "QA"})
    assert (r.status_code == 201) is allowed, r.text
    if not allowed:
        assert r.status_code == 403
    assert client.get(_url(ws_repo)).json()["can_manage"] is allowed


def test_repo_creator_with_user_role_cannot_manage(client, ws_repo, support_ws, make_user, db, monkeypatch):
    other = make_user()
    support_ws.owner_id = other.id     # the repo owner is no longer the workspace owner
    db.flush()
    _roles(monkeypatch, ws_repo.owner, ["user"])
    assert client.post(_url(ws_repo), json={"label": "QA"}).status_code == 403


def test_agents_cannot_manage(client, ws_repo, agent_user):
    client.set_user(agent_user)
    assert client.post(_url(ws_repo), json={"label": "QA"}).status_code in (403, 404)


def test_anyone_with_access_changes_status_and_it_is_recorded(client, ws_repo, make_issue, make_user,
                                                              monkeypatch, db):
    issue = make_issue()
    member = make_user()
    _roles(monkeypatch, member, ["user"])
    client.set_user(member)
    r = client.patch(_iss(ws_repo, issue), json={"status": "blocked"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "blocked"
    ev = (db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id,
                                       IssueEvent.event_type == "status_changed").all())
    assert len(ev) == 1


def test_closed_closes_and_other_status_reopens(client, ws_repo, make_issue, db):
    issue = make_issue()
    r = client.patch(_iss(ws_repo, issue), json={"status": "closed"})
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "closed" and r.json()["status"] == "closed"
    r = client.patch(_iss(ws_repo, issue), json={"status": "waiting"})
    assert r.json()["state"] == "open" and r.json()["status"] == "waiting"


def test_closing_by_state_sets_status_closed(client, ws_repo, make_issue):
    issue = make_issue()
    client.patch(_iss(ws_repo, issue), json={"status": "blocked"})
    r = client.patch(_iss(ws_repo, issue), json={"state": "closed"})
    assert r.json()["status"] == "closed"
    r = client.patch(_iss(ws_repo, issue), json={"state": "open"})
    assert r.json()["status"] == "open"


def test_unknown_hidden_and_conflicting_statuses_are_refused(client, ws_repo, make_issue):
    issue = make_issue()
    assert client.patch(_iss(ws_repo, issue), json={"status": "nope"}).status_code == 422
    client.patch(_url(ws_repo, "/waiting"), json={"hidden": True})
    assert client.patch(_iss(ws_repo, issue), json={"status": "waiting"}).status_code == 409
    assert client.patch(_iss(ws_repo, issue), json={"status": "closed", "state": "open"}).status_code == 422


def test_issues_in_hidden_status_stay_and_are_counted(client, ws_repo, make_issue):
    issue = make_issue()
    client.patch(_iss(ws_repo, issue), json={"status": "waiting"})
    r = client.patch(_url(ws_repo, "/waiting"), json={"hidden": True})
    s = next(s for s in r.json()["statuses"] if s["key"] == "waiting")
    assert s["hidden"] and s["issue_count"] == 1
