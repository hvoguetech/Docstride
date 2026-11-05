"""Track hierarchy (docs/agent-loop-plan.md §2.3, phase 2): a track extends one parent, inherits its phases,
changes one by key, adds one at a position, removes one; the parent's later edits flow in; one level;
setting / clearing a parent and deleting a parent keep phases as they were; issues resolve to the child's
phases; roll-ups count a child under its parent (Agents live, the digest).

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.track import PhaseTemplate, Track

MOBILE = [
    {"key": "implement", "label": "Implement", "owner": {"kind": "agent_role", "role": "developer"}},
    {"key": "build", "label": "Build APK", "owner": {"kind": "agent_role", "role": "builder"},
     "produces": {"artifact": "apk"}, "requires": ["implement"], "auto": {"command": "build-android"}},
    {"key": "device_test", "label": "Device test", "owner": {"kind": "agent_role", "role": "tester"},
     "produces": {"check": "device_test"}},
    {"key": "review", "label": "Review", "owner": {"kind": "person"}},
]
BUILD_IPA = {"key": "build", "label": "Build IPA", "owner": {"kind": "agent_role", "role": "builder"},
             "produces": {"artifact": "ipa"}, "requires": ["implement"], "auto": {"command": "build-ios"}}
TESTFLIGHT = {"key": "testflight", "label": "TestFlight beta", "owner": {"kind": "agent_role", "role": "tester"},
              "produces": {"check": "manual_qa"}}


@pytest.fixture()
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _tracks(ws):
    return f"/api/v1/workspaces/{ws.slug}/tracks"


def _create(client, ws, key, label, phases=None, **extra):
    r = client.post(_tracks(ws), json={"key": key, "label": label, **({"phases": phases} if phases else {}), **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _get(client, ws, track_id):
    return next(t for t in client.get(_tracks(ws)).json()["tracks"] if t["id"] == track_id)


def _keys(t):
    return [p["key"] for p in t["phases"]]


def test_a_child_inherits_changes_adds_and_removes(client, db, support_ws, ws_repo):
    _create(client, support_ws, "general", "General")
    mobile = _create(client, support_ws, "mobile", "Mobile", MOBILE)
    # a new child starts with every phase of its parent, storing nothing of its own
    android = _create(client, support_ws, "android", "Android", parent_track_id=mobile["id"])
    assert _keys(android) == _keys(mobile) and set(android["phase_sources"]) == {"inherited"}
    assert android["parent"]["label"] == "Mobile" and android["removed_phases"] == []
    assert db.query(PhaseTemplate).filter(PhaseTemplate.track_id == android["id"]).count() == 0

    # iOS: changes Build (by key), adds TestFlight after it, removes Device test
    ios = _create(client, support_ws, "ios", "iOS", parent_track_id=mobile["id"])
    flat = [MOBILE[0], BUILD_IPA, TESTFLIGHT, MOBILE[3]]
    r = client.put(f"{_tracks(support_ws)}/{ios['id']}/phases", json={"phases": flat})
    assert r.status_code == 200, r.text
    ios = r.json()
    assert _keys(ios) == ["implement", "build", "testflight", "review"]
    assert ios["phase_sources"] == ["inherited", "changed", "added", "inherited"]
    assert ios["removed_phases"] == [{"key": "device_test", "label": "Device test"}]
    stored = db.query(PhaseTemplate).filter(PhaseTemplate.track_id == ios["id"]).order_by(PhaseTemplate.position).all()
    assert [(p.key, p.after_key) for p in stored] == [("build", "implement"), ("testflight", "build")]
    assert db.get(Track, ios["id"]).removed_phase_keys == ["device_test"]

    # the parent's later edits flow in, except where the child differs
    mob2 = [{**MOBILE[0], "label": "Code it"}, MOBILE[1],
            {"key": "lint", "label": "Lint", "owner": {"kind": "agent_role", "role": "developer"}, "produces": {"check": "lint"}},
            MOBILE[2], MOBILE[3]]
    r = client.put(f"{_tracks(support_ws)}/{mobile['id']}/phases", json={"phases": mob2})
    assert r.status_code == 200, r.text
    assert sorted(c["label"] for c in r.json()["children"]) == ["Android", "iOS"]
    ios, android = _get(client, support_ws, ios["id"]), _get(client, support_ws, android["id"])
    assert _keys(android) == ["implement", "build", "lint", "device_test", "review"]
    assert android["phases"][0]["label"] == "Code it"
    assert _keys(ios) == ["implement", "build", "testflight", "lint", "review"]
    assert ios["phases"][0]["label"] == "Code it" and ios["phases"][1]["label"] == "Build IPA"

    # a changed phase set back to the parent's is no longer stored
    flat = [dict(p) for p in ios["phases"]]
    flat[1] = dict(MOBILE[1])
    r = client.put(f"{_tracks(support_ws)}/{ios['id']}/phases", json={"phases": flat})
    assert r.json()["phase_sources"] == ["inherited", "inherited", "added", "inherited", "inherited"]

    # the track list nests nothing on the server; each child names its parent, each parent its children
    listed = {t["key"]: t for t in client.get(_tracks(support_ws)).json()["tracks"]}
    assert listed["ios"]["parent_track_id"] == mobile["id"] and listed["general"]["children"] == []


def test_issues_resolve_to_the_child_and_name_the_parent(client, db, support_ws, ws_repo, make_issue):
    _create(client, support_ws, "general", "General")
    mobile = _create(client, support_ws, "mobile", "Mobile", MOBILE)
    ios = _create(client, support_ws, "ios", "iOS", parent_track_id=mobile["id"])
    client.put(f"{_tracks(support_ws)}/{ios['id']}/phases", json={"phases": [MOBILE[0], BUILD_IPA, TESTFLIGHT, MOBILE[3]]})
    issue = make_issue()
    base = f"/api/v1/repos/{ws_repo.owner.username}/{ws_repo.name}/issues/{issue.number}"
    assert client.put(f"{base}/track", json={"track_id": ios["id"]}).status_code == 200
    v = client.get(f"{base}/phases").json()
    assert [s["key"] for s in v["steps"]] == ["implement", "build", "testflight", "review"]
    assert v["track"]["label"] == "iOS" and v["track"]["parent"]["label"] == "Mobile"
    assert {"id": ios["id"], "key": "ios", "label": "iOS", "parent": {"id": mobile["id"], "key": "mobile", "label": "Mobile"}} in v["tracks"]
    n = client.get(f"{base}/next").json()
    assert n["phases"]["track"]["parent"]["key"] == "mobile"
    # a round started now stores the child's phases
    assert [p["key"] for p in n["phases"]["steps"]][2] == "testflight"


def test_one_level_and_keeping_phases(client, db, support_ws, ws_repo):
    _create(client, support_ws, "general", "General")
    mobile = _create(client, support_ws, "mobile", "Mobile", MOBILE)
    ios = _create(client, support_ws, "ios", "iOS", parent_track_id=mobile["id"])
    url = lambda t: f"{_tracks(support_ws)}/{t['id']}"   # noqa: E731
    # one level: a child can't be a parent, a parent can't become a child, nothing extends itself
    r = client.post(_tracks(support_ws), json={"key": "ipad", "label": "iPad", "parent_track_id": ios["id"]})
    assert r.status_code == 422 and "one level" in r.text
    other = _create(client, support_ws, "backend", "Backend")
    assert client.patch(url(mobile), json={"parent_track_id": other["id"]}).status_code == 422
    assert client.patch(url(other), json={"parent_track_id": other["id"]}).status_code == 422

    # extending keeps a track's phases exactly; matching ones become inherited
    web = _create(client, support_ws, "web", "Web", [MOBILE[0], TESTFLIGHT, MOBILE[3]])
    r = client.patch(url(web), json={"parent_track_id": mobile["id"]})
    assert r.status_code == 200, r.text
    assert _keys(r.json()) == ["implement", "testflight", "review"]
    assert r.json()["phase_sources"] == ["inherited", "added", "inherited"]
    assert {p["key"] for p in r.json()["removed_phases"]} == {"build", "device_test"}
    # …even when its order differs from the parent's (the moved phase is stored as its own)
    odd = _create(client, support_ws, "odd", "Odd", [MOBILE[3], MOBILE[0]])
    r = client.patch(url(odd), json={"parent_track_id": mobile["id"]})
    assert _keys(r.json()) == ["review", "implement"]
    # stopping keeps them too, now as its own
    r = client.patch(url(web), json={"parent_track_id": None})
    assert r.json()["parent"] is None and _keys(r.json()) == ["implement", "testflight", "review"]
    assert set(r.json()["phase_sources"]) == {"own"}
    # a rename leaves the parent alone
    r = client.patch(url(ios), json={"label": "iPhone"})
    assert r.json()["parent"]["key"] == "mobile"

    # deleting a parent: its children keep the phases they had
    before = _keys(_get(client, support_ws, ios["id"]))
    assert client.delete(url(mobile)).status_code == 204
    after = _get(client, support_ws, ios["id"])
    assert after["parent"] is None and _keys(after) == before


def test_rollups_count_a_child_under_its_parent(client, db, support_ws, ws_repo, make_issue, owner):
    from app.models.feedback import FeedbackItem
    from app.services import agent_digest, track_rollup
    general = _create(client, support_ws, "general", "General")
    mobile = _create(client, support_ws, "mobile", "Mobile", MOBILE)
    android = _create(client, support_ws, "android", "Android", parent_track_id=mobile["id"])
    ios = _create(client, support_ws, "ios", "iOS", parent_track_id=mobile["id"])
    issues = [make_issue() for _ in range(5)]
    for i, t in zip(issues, (android, android, ios, mobile, None)):
        i.track_id = t["id"] if t else None
    issues[1].status = "dev_done"
    db.add(FeedbackItem(issue_id=issues[2].id, body="Crash", severity="blocker", status="open"))
    db.flush()
    rows = track_rollup.rollup(db, [ws_repo.id])
    by = {r["track"]["key"]: r for r in rows}
    assert by["mobile"]["open"] == 4 and by["mobile"]["waiting_on_people"] == 1 and by["mobile"]["open_blockers"] == 1
    assert [(c["track"]["key"], c["open"]) for c in by["mobile"]["children"]] == [("android", 2), ("ios", 1)]
    assert by["general"]["open"] == 1 and by["general"]["children"] == []
    assert track_rollup.digest_line(rows) == "By track: General 1 open · Mobile 4 open (Android 2, iOS 1), 1 blocker open"
    live = client.get(f"/api/v1/workspaces/{support_ws.slug}/agent-changes/live").json()
    assert [r["track"]["key"] for r in live["by_track"]] == ["general", "mobile"]
    d = {"workspace": "w", "issue_changes": 1, "undone": 0, "outputs": 0, "stale_outputs": [], "pending_drafts": 0,
         "questions_waiting": 0, "by_track": rows}
    assert "• By track: General 1 open · Mobile 4 open (Android 2, iOS 1), 1 blocker open" in agent_digest.render(d)
