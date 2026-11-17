"""Tracks and phases (docs/agent-loop-plan.md, step 1): workspace tracks, the five-level resolution of an
issue's phases, the per-issue override, people-only changes, events, subtasks and /next.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.issue import Issue
from app.models.issue_event import IssueEvent

MOBILE = [
    {"key": "implement", "label": "Implement", "owner": {"kind": "agent_role", "role": "developer"}},
    {"key": "build", "label": "Build APK", "owner": {"kind": "agent_role", "role": "builder"},
     "produces": {"artifact": "apk"}, "requires": ["implement"], "auto": {"command": "build-android"}},
    {"key": "device_test", "label": "Device test", "owner": {"kind": "agent_role", "role": "tester"},
     "produces": {"check": "device_test"}},
    {"key": "review", "label": "Review", "owner": {"kind": "person"}},
]
DOCS = [
    {"key": "draft", "label": "Draft", "owner": {"kind": "agent_role", "role": "doc_author"}},
    {"key": "review", "label": "Review", "owner": {"kind": "person"}},
]


@pytest.fixture()
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


@pytest.fixture()
def ws_agent(db, make_user, support_ws, ws_repo):
    a = make_user(user_type="agent")
    a.agent_workspace_id = support_ws.id
    a.agent_definition_key = "spec_writer"
    from app.core.security import generate_api_key, set_user_api_key
    set_user_api_key(a, generate_api_key())
    db.flush()
    return a


def _tracks(ws):
    return f"/api/v1/workspaces/{ws.slug}/tracks"


def _repo_base(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def _issue_base(repo, issue):
    return f"{_repo_base(repo)}/issues/{issue.number}"


def _create(client, ws, key, label, phases=None, **extra):
    r = client.post(_tracks(ws), json={"key": key, "label": label, **({"phases": phases} if phases else {}), **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _phases(client, repo, issue):
    r = client.get(f"{_issue_base(repo, issue)}/phases")
    assert r.status_code == 200, r.text
    return r.json()


def _keys(view):
    return [s["key"] for s in view["steps"]]


def test_builtin_phases_without_a_workspace(client, repo, make_issue):
    view = _phases(client, repo, make_issue())
    assert view["source"] == "builtin" and _keys(view) == ["implement", "review"]
    assert view["current"] == "implement" and [s["state"] for s in view["steps"]] == ["current", "pending"]


def test_resolution_order(client, db, support_ws, ws_repo, make_issue):
    issue = make_issue()
    general = _create(client, support_ws, "general", "General")
    assert general["is_default"] is True            # the first track becomes the default
    assert _phases(client, ws_repo, issue)["source"] == "workspace"

    mobile = _create(client, support_ws, "mobile", "Mobile", MOBILE)
    r = client.put(f"{_repo_base(ws_repo)}/default-track", json={"track_id": mobile["id"]})
    assert r.status_code == 200, r.text
    view = _phases(client, ws_repo, issue)
    assert view["source"] == "repo" and _keys(view) == ["implement", "build", "device_test", "review"]
    build = view["steps"][1]
    assert build["produces"] == {"artifact": "apk"} and build["auto"] == {"command": "build-android"}

    docs = _create(client, support_ws, "docs", "Docs", DOCS)
    view = client.put(f"{_issue_base(ws_repo, issue)}/track", json={"track_id": docs["id"]}).json()
    assert view["source"] == "track" and view["track"]["key"] == "docs" and _keys(view) == ["draft", "review"]

    custom = [DOCS[0], {"key": "legal", "label": "Legal check", "owner": {"kind": "person", "username": "counsel"}},
              DOCS[1]]
    view = client.put(f"{_issue_base(ws_repo, issue)}/phases", json={"phases": custom}).json()
    assert view["source"] == "issue" and view["customized"] is True and _keys(view) == ["draft", "legal", "review"]

    view = client.put(f"{_issue_base(ws_repo, issue)}/phases", json={"phases": None}).json()
    assert view["source"] == "track" and view["customized"] is False
    view = client.put(f"{_issue_base(ws_repo, issue)}/track", json={"track_id": None}).json()
    assert view["source"] == "repo" and view["track"]["key"] == "mobile"


@pytest.mark.parametrize("bad, words", [
    ([{"key": "x", "owner": {"kind": "robot"}}], "owner kind"),
    ([{"key": "a", "owner": {"kind": "person"}}, {"key": "a", "owner": {"kind": "person"}}], "used twice"),
    ([{"key": "test", "owner": {"kind": "person"}, "requires": ["build"]}], "earlier phase"),
    ([{"key": "Build APK", "owner": {"kind": "person"}}], "short slug"),
    ([{"key": "build", "owner": {"kind": "agent_role"}}], "needs a role"),
    ([{"key": "build", "owner": {"kind": "person"}, "produces": {"artifact": "apk", "check": "lint"}}], "produces"),
    ([], "at least one phase"),
])
def test_bad_phases_are_refused(client, support_ws, ws_repo, make_issue, bad, words):
    r = client.put(f"{_issue_base(ws_repo, make_issue())}/phases", json={"phases": bad})
    assert r.status_code == 422 and words in r.text


def test_agents_cannot_change_tracks_or_phases(client, support_ws, ws_repo, ws_agent, make_issue, owner):
    issue = make_issue()
    track = _create(client, support_ws, "mobile", "Mobile", MOBILE)
    client.set_user(ws_agent)
    assert client.put(f"{_issue_base(ws_repo, issue)}/phases", json={"phases": DOCS}).status_code == 403
    assert client.put(f"{_issue_base(ws_repo, issue)}/track", json={"track_id": track["id"]}).status_code == 403
    assert client.post(_tracks(support_ws), json={"key": "x", "label": "X"}).status_code == 403
    assert client.put(f"{_tracks(support_ws)}/{track['id']}/phases", json={"phases": DOCS}).status_code == 403
    r = client.get(_tracks(support_ws))                # reading is fine
    assert r.status_code == 200 and {t["key"] for t in r.json()["tracks"]} == {"mobile"}
    assert _phases(client, ws_repo, issue)["source"] == "workspace"
    client.set_user(owner)


def test_changes_are_issue_events(client, db, support_ws, ws_repo, make_issue):
    issue = make_issue()
    _create(client, support_ws, "general", "General")
    docs = _create(client, support_ws, "docs", "Docs", DOCS)
    client.put(f"{_issue_base(ws_repo, issue)}/track", json={"track_id": docs["id"]})
    client.put(f"{_issue_base(ws_repo, issue)}/phases", json={"phases": DOCS[:1]})
    ev = {e.event_type: e for e in db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id).all()}
    assert ev["track_changed"].payload["old_value"] == "General" and ev["track_changed"].payload["new_value"] == "Docs"
    assert ev["phases_changed"].payload["old_value"] == "Draft → Review"
    assert ev["phases_changed"].payload["new_value"] == "Draft"


def test_track_management(client, support_ws, ws_repo):
    general = _create(client, support_ws, "general", "General")
    mobile = _create(client, support_ws, "mobile", "Mobile", MOBILE)
    assert client.post(_tracks(support_ws), json={"key": "mobile", "label": "Again"}).status_code == 409
    assert client.delete(f"{_tracks(support_ws)}/{general['id']}").status_code == 409   # the default
    r = client.patch(f"{_tracks(support_ws)}/{mobile['id']}", json={"is_default": True, "label": "Android"})
    assert r.status_code == 200 and r.json()["is_default"] is True and r.json()["label"] == "Android"
    body = client.get(_tracks(support_ws)).json()
    listed = {t["key"]: t for t in body["tracks"]}
    assert listed["general"]["is_default"] is False
    assert [(p["name"], p["default_track_id"]) for p in body["projects"]] == [(ws_repo.name, None)]
    r = client.put(f"{_tracks(support_ws)}/{mobile['id']}/phases", json={"phases": DOCS})
    assert r.status_code == 200 and [p["key"] for p in r.json()["phases"]] == ["draft", "review"]
    assert client.delete(f"{_tracks(support_ws)}/{general['id']}").status_code == 204


def test_next_carries_phases(client, support_ws, ws_repo, make_issue):
    issue = make_issue()
    _create(client, support_ws, "mobile", "Mobile", MOBILE)
    n = client.get(f"{_issue_base(ws_repo, issue)}/next").json()
    assert n["stage"]["key"] == "ready"                 # unchanged for old clients
    assert n["phases"]["track"]["key"] == "mobile" and n["phases"]["current"] == "implement"
    assert [s["state"] for s in n["phases"]["steps"]] == ["current", "pending", "pending", "pending"]


def test_subtasks_take_a_track_and_phases(client, db, support_ws, ws_repo, make_issue):
    _create(client, support_ws, "general", "General")
    mobile = _create(client, support_ws, "mobile", "Mobile", MOBILE)
    parent = make_issue()
    client.put(f"{_issue_base(ws_repo, parent)}/track", json={"track_id": mobile["id"]})
    _create(client, support_ws, "docs", "Docs", DOCS)
    bad = client.post(f"{_issue_base(ws_repo, parent)}/subtasks", json={"items": [{"title": "X", "track": "nope"}]})
    assert bad.status_code == 422
    r = client.post(f"{_issue_base(ws_repo, parent)}/subtasks", json={"items": [
        {"title": "Docs page", "track": "docs"},
        {"title": "Android build", "phases": MOBILE[:2]},
        {"title": "Same as parent"},
    ]})
    assert r.status_code == 201, r.text
    by = {c["title"]: db.query(Issue).filter(Issue.id == c["id"]).one() for c in r.json()["created"]}
    assert _phases(client, ws_repo, by["Docs page"])["track"]["key"] == "docs"
    custom = _phases(client, ws_repo, by["Android build"])
    assert custom["source"] == "issue" and _keys(custom) == ["implement", "build"]
    same = _phases(client, ws_repo, by["Same as parent"])
    assert same["source"] == "track" and same["track"]["key"] == "mobile"
