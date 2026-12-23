"""Rounds and hand-offs (docs/agent-loop-plan.md, step 2): a coder → builder → tester → person chain, send
back into round 2, the person accepting by closing, whose turn it is at every step, auto commands and
trigger events, release, routing, people picking up, mid-round phase changes and validation.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.command import Command, CommandInvocation, CommandTrigger
from app.models.issue import Comment
from app.models.orchestration import EventOutbox
from app.models.round import Handoff, IssueRound

MOBILE = [
    {"key": "implement", "label": "Implement", "owner": {"kind": "agent_role", "role": "developer"}},
    {"key": "build", "label": "Build APK", "owner": {"kind": "agent_role", "role": "builder"},
     "produces": {"artifact": "apk"}, "requires": ["implement"], "auto": {"command": "build-android"}},
    {"key": "device_test", "label": "Device test", "owner": {"kind": "agent_role", "role": "tester"},
     "produces": {"check": "device_test"}},
    {"key": "review", "label": "Review", "owner": {"kind": "person"}},
]


@pytest.fixture()
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


@pytest.fixture()
def make_agent(db, make_user, support_ws, ws_repo):
    from app.core.security import generate_api_key, set_user_api_key

    def _make(role):
        a = make_user(user_type="agent")
        a.agent_workspace_id = support_ws.id
        a.agent_definition_key = role
        set_user_api_key(a, generate_api_key())
        db.flush()
        return a
    return _make


@pytest.fixture()
def crew(make_agent):
    return {"coder": make_agent("developer"), "builder": make_agent("builder"), "tester": make_agent("tester")}


@pytest.fixture()
def mobile(client, support_ws, ws_repo):
    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/tracks", json={"key": "mobile", "label": "Mobile", "phases": MOBILE})
    assert r.status_code == 201, r.text
    return r.json()


def _repo(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def _iss(repo, issue):
    return f"{_repo(repo)}/issues/{issue.number}"


def _agent(client, repo, issue, verb, **body):
    return client.post(f"{_repo(repo)}/agent/{verb}", params={"issue_number": issue.number}, json=body)


def _next(client, repo, issue):
    r = client.get(f"{_iss(repo, issue)}/next")
    assert r.status_code == 200, r.text
    return r.json()


def _states(n):
    return [s["state"] for s in n["round"]["steps"]]


def _kinds(n):
    return [l["kind"] for l in n["ledger"]]


def _as(client, user):
    client.set_user(user)
    return client


def test_coder_builder_tester_person_chain(client, db, support_ws, ws_repo, mobile, crew, make_issue, owner):
    coder, builder, tester = crew["coder"], crew["builder"], crew["tester"]
    cmd = Command(workspace_id=support_ws.id, slug="build-android", title="Build Android", agent_user_id=builder.id)
    db.add(cmd)
    db.flush()
    issue = make_issue()

    # round 1 starts with the first claim; the first phase is the coder's
    r = _agent(_as(client, coder), ws_repo, issue, "claim-issue")
    assert r.status_code == 200, r.text
    assert r.json()["round"] == 1 and r.json()["phase"] == "implement"
    n = _next(_as(client, owner), ws_repo, issue)
    assert n["round"]["number"] == 1 and n["round"]["trigger"] == "initial"
    assert _states(n) == ["current", "pending", "pending", "pending"]
    assert n["round"]["handoff"]["claimed_by"]["username"] == coder.username
    assert n["ledger"][0]["kind"] == "building" and n["ledger"][0]["title"] == f"{coder.username} is on Implement"

    # coder → the builder role: unlocked, still in progress, the auto command started
    r = _agent(_as(client, coder), ws_repo, issue, "hand-off", commit="a1b2c3d4e5", note="release build please")
    assert r.status_code == 200, r.text
    assert r.json()["phase"] == "build" and r.json()["handed_to"] == "a builder agent"
    db.refresh(issue)
    assert issue.status == "in_progress" and not issue.is_locked
    inv = db.query(CommandInvocation).filter(CommandInvocation.command_id == cmd.id).one()
    assert inv.payload["event"] == "handoff_created" and inv.payload["data"]["to_role"] == "builder"
    n = _next(_as(client, owner), ws_repo, issue)
    assert _states(n) == ["done", "waiting", "pending", "pending"]
    waiting = n["ledger"][0]
    assert waiting["kind"] == "handoff_waiting" and waiting["title"] == "Waiting for a builder agent"
    assert "about a1b2c3d" in waiting["detail"] and "started the build-android command" in waiting["detail"]
    assert n["round"]["steps"][1]["who"] == {"kind": "role", "username": None, "role": "builder"}

    # not the tester's or the coder's turn
    r = _agent(_as(client, tester), ws_repo, issue, "claim-handoff")
    assert r.status_code == 409 and "waiting for a builder agent" in r.text
    assert _agent(_as(client, coder), ws_repo, issue, "claim-issue").status_code == 409

    # builder takes it, builds, hands to the tester role
    r = _agent(_as(client, builder), ws_repo, issue, "claim-handoff")
    assert r.status_code == 200 and r.json()["phase"] == "build", r.text
    n = _next(_as(client, owner), ws_repo, issue)
    assert _states(n) == ["done", "current", "pending", "pending"]
    assert n["ledger"][0]["title"] == f"{builder.username} is on Build APK"
    assert f"handed off by {coder.username}" in n["ledger"][0]["detail"]
    assert _as(client, builder).post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "apk", "url": "https://example.test/app.apk"}).status_code == 201
    assert _agent(_as(client, builder), ws_repo, issue, "hand-off", artifact_id="build-12").status_code == 200

    # tester claims with claim_issue (the same as claim_handoff inside a round), hands to the person
    assert _agent(_as(client, tester), ws_repo, issue, "claim-issue").status_code == 200
    assert _as(client, tester).post(f"{_iss(ws_repo, issue)}/checks", json={"kind": "device_test", "status": "pass"}).status_code == 201
    r = _agent(_as(client, tester), ws_repo, issue, "hand-off", note="device test passed")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "dev_done" and r.json()["phase"] == "review"
    n = _next(_as(client, owner), ws_repo, issue)
    assert _states(n) == ["done", "done", "done", "waiting"]
    review = n["ledger"][0]
    assert review["kind"] == "review" and review["owner"]["kind"] == "you"
    assert review["title"] == f"{tester.username} handed round 1 to you — review it"
    assert {a["key"] for a in review["actions"]} == {"close", "send_back"}

    # the person sends it back: round 2, its first phase straight back to the coder
    r = client.post(f"{_iss(ws_repo, issue)}/next/send-back", json={"reason": "Login crashes on Android 14"})
    assert r.status_code == 200, r.text
    n = r.json()
    assert n["round"]["number"] == 2 and n["round"]["trigger"] == "send_back"
    assert n["round"]["goal"] == "Login crashes on Android 14"
    assert n["rounds"][0]["outcome"] == "sent_back" and n["rounds"][0]["reason"] == "Login crashes on Android 14"
    assert n["rounds"][0]["chain"] == [coder.username, builder.username, tester.username]
    h = n["round"]["handoff"]
    assert h["status"] == "pending" and h["to"]["kind"] == "agent" and h["to"]["username"] == coder.username
    assert "handoff_routed" in _kinds(n)
    assert _agent(_as(client, builder), ws_repo, issue, "claim-issue").status_code == 409
    assert _agent(_as(client, coder), ws_repo, issue, "claim-handoff").status_code == 200

    # the send-back question must be answered before the review hand-off; mark_dev_done = hand to review
    assert _agent(client, ws_repo, issue, "mark-dev-done").status_code == 409
    qs = client.get(f"{_iss(ws_repo, issue)}/questions").json()
    qs = qs.get("questions", qs) if isinstance(qs, dict) else qs
    for q in qs:
        client.post(f"{_iss(ws_repo, issue)}/questions/{q['id']}/answer", json={"text": "Fixed the token refresh"})
    r = _agent(client, ws_repo, issue, "mark-dev-done")
    assert r.status_code == 200, r.text
    # mark_dev_done hands to the next check — the rebuilt code goes through Build APK and the device test again
    assert r.json()["round"] == 2 and r.json()["phase"] == "build", r.text
    assert _agent(_as(client, builder), ws_repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "apk", "url": "https://example.test/app2.apk"}).status_code == 201
    assert _agent(client, ws_repo, issue, "hand-off").status_code == 200
    assert _agent(_as(client, tester), ws_repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(ws_repo, issue)}/checks", json={"kind": "device_test", "status": "pass"}).status_code == 201
    r = _agent(client, ws_repo, issue, "hand-off")
    assert r.status_code == 200 and r.json()["phase"] == "review" and r.json()["status"] == "dev_done", r.text

    # closing accepts the round
    _as(client, owner)
    assert client.patch(_iss(ws_repo, issue), json={"state": "closed"}).status_code == 200
    rnd = db.query(IssueRound).filter(IssueRound.issue_id == issue.id, IssueRound.number == 2).one()
    assert rnd.outcome == "accepted" and rnd.closed_at is not None
    n = _next(client, ws_repo, issue)
    assert n["round"]["outcome"] == "accepted" and _states(n) == ["done"] * 4


def test_events_and_triggers(client, db, support_ws, ws_repo, mobile, crew, make_issue, owner, monkeypatch):
    from app.services import command_dispatch
    from app.services.event_bus import event_bus
    cmd = Command(workspace_id=support_ws.id, slug="ping-tester", title="Ping the tester")
    db.add(cmd)
    db.flush()
    db.add(CommandTrigger(command_id=cmd.id, workspace_id=support_ws.id, event_key="handoff_created",
                          filter={"to_role": "tester"}))
    db.flush()
    seen = []
    spy = lambda event_type, data: seen.append((event_type, data))  # noqa: E731
    for ev in ("round_opened", "handoff_created", "handoff_claimed"):
        monkeypatch.setitem(event_bus._handlers, ev, [spy])   # the command dispatcher is driven below on this session
    issue = make_issue()
    _agent(_as(client, crew["coder"]), ws_repo, issue, "claim-issue")
    _agent(client, ws_repo, issue, "hand-off")
    _agent(_as(client, crew["builder"]), ws_repo, issue, "claim-handoff")
    client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "apk", "url": "https://example.test/app.apk"})
    _agent(client, ws_repo, issue, "hand-off")          # → device test, for the tester role
    assert [e for e, _ in seen] == ["round_opened", "handoff_created", "handoff_claimed", "handoff_created",
                                    "handoff_claimed", "handoff_created"]
    made = [command_dispatch.on_event(e, d, db=db) for e, d in seen if e == "handoff_created"]
    assert made == [0, 0, 1]                            # the trigger filters on to_role
    inv = db.query(CommandInvocation).filter(CommandInvocation.command_id == cmd.id).one()
    assert inv.payload["data"]["phase"] == "device_test" and inv.payload["data"]["round"]["number"] == 1
    assert inv.payload["data"]["actor"]["user_type"] == "agent"
    types = {e.event_type for e in db.query(EventOutbox).all()}
    assert {"round_opened", "handoff_created", "handoff_claimed"} <= types


def test_release_puts_the_handoff_back_for_the_role(client, db, ws_repo, mobile, crew, make_issue, make_agent):
    issue = make_issue()
    _agent(_as(client, crew["coder"]), ws_repo, issue, "claim-issue")
    _agent(client, ws_repo, issue, "hand-off")
    _agent(_as(client, crew["builder"]), ws_repo, issue, "claim-handoff")
    r = client.post(f"{_repo(ws_repo)}/agent/release", json={"issue_number": issue.number, "reason": "out of disk"})
    assert r.status_code == 200 and r.json()["status"] == "in_progress"
    h = db.query(Handoff).filter(Handoff.issue_id == issue.id, Handoff.phase_key == "build").one()
    assert h.status == "pending" and h.to_kind == "agent_role" and h.claimed_by_id is None
    other = make_agent("builder")
    assert _agent(_as(client, other), ws_repo, issue, "claim-handoff").status_code == 200


def test_routing_retargets_a_pending_handoff(client, db, ws_repo, mobile, crew, make_issue, make_agent, owner):
    issue = make_issue()
    _agent(_as(client, crew["coder"]), ws_repo, issue, "claim-issue")
    _agent(client, ws_repo, issue, "hand-off")
    second = make_agent("builder")
    r = _as(client, owner).post(f"{_iss(ws_repo, issue)}/next/route", json={"agent": second.username})
    assert r.status_code == 200, r.text
    h = r.json()["round"]["handoff"]
    assert h["to"]["kind"] == "agent" and h["to"]["username"] == second.username
    assert _agent(_as(client, crew["builder"]), ws_repo, issue, "claim-handoff").status_code == 409
    assert _agent(_as(client, second), ws_repo, issue, "claim-handoff").status_code == 200


def test_a_person_picks_up_and_hands_on(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    assert _as(client, owner).post(f"{_iss(ws_repo, issue)}/lock", json={}).status_code == 200
    n = _next(client, ws_repo, issue)
    assert n["round"]["number"] == 1 and n["round"]["handoff"]["claimed_by"]["username"] == owner.username
    line = n["ledger"][0]
    assert line["title"] == f"{owner.username} is on Implement"
    assert {"key": "hand_on", "label": "Done — hand to Build APK"} in line["actions"]
    r = _agent(client, ws_repo, issue, "hand-off", commit="feedbeef")
    assert r.status_code == 200 and r.json()["phase"] == "build", r.text
    # a person may also take a phase handed to an agent role
    assert client.post(f"{_iss(ws_repo, issue)}/lock", json={}).status_code == 200
    assert _next(client, ws_repo, issue)["round"]["handoff"]["claimed_by"]["username"] == owner.username


def test_phase_changes_mid_round(client, db, support_ws, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _agent(_as(client, crew["coder"]), ws_repo, issue, "claim-issue")
    _agent(client, ws_repo, issue, "hand-off")
    _agent(_as(client, crew["builder"]), ws_repo, issue, "claim-handoff")
    # editing the track's template never rewrites the round in progress
    _as(client, owner).put(f"/api/v1/workspaces/{support_ws.slug}/tracks/{mobile['id']}/phases", json={"phases": MOBILE[:2]})
    assert [s["key"] for s in _next(client, ws_repo, issue)["round"]["steps"]] == ["implement", "build", "device_test", "review"]
    # customizing this issue applies from the current phase on
    custom = [MOBILE[0], MOBILE[1], {"key": "security", "label": "Security review", "owner": {"kind": "person"}}, MOBILE[3]]
    assert client.put(f"{_iss(ws_repo, issue)}/phases", json={"phases": custom}).status_code == 200
    n = _next(client, ws_repo, issue)
    assert [s["key"] for s in n["round"]["steps"]] == ["implement", "build", "security", "review"]
    assert _states(n) == ["done", "current", "pending", "pending"]


def test_hand_off_rules(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    coder = crew["coder"]
    r = _agent(_as(client, coder), ws_repo, issue, "hand-off")
    assert r.status_code == 409 and "claim it first" in r.text
    _agent(client, ws_repo, issue, "claim-issue")
    assert _agent(client, ws_repo, issue, "hand-off", phase="nope").status_code == 422
    assert _agent(client, ws_repo, issue, "hand-off", phase="implement").status_code == 422     # not backwards
    assert _agent(_as(client, crew["builder"]), ws_repo, issue, "hand-off").status_code == 423  # not theirs
    # handing to a person by name who has no access is refused
    assert _agent(_as(client, coder), ws_repo, issue, "hand-off", to="nobody-here").status_code == 422
    # an agent can't jump past a phase that produces something (Build APK produces the apk)
    r = _agent(client, ws_repo, issue, "hand-off", phase="device_test")
    assert r.status_code == 422 and "can't skip Build APK" in r.text, r.text


def test_work_is_tagged_with_its_round(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _agent(_as(client, crew["coder"]), ws_repo, issue, "claim-issue")
    r = _as(client, owner).post(f"{_iss(ws_repo, issue)}/comments", json={"body": "looks good so far"})
    assert r.status_code == 201, r.text
    rnd = db.query(IssueRound).filter(IssueRound.issue_id == issue.id).one()
    c = db.query(Comment).filter(Comment.issue_id == issue.id, Comment.body == "looks good so far").one()
    assert c.round_id == rnd.id


def test_a_person_force_releases_an_agents_claim(client, db, ws_repo, mobile, crew, make_issue, make_user, owner, monkeypatch):
    """§4 people-only: force-release a hand-off. The repo owner or the accountable person may release an
    agent's claim (the claimed hand-off goes back to waiting for its owner); without force, or as an agent,
    it's refused."""
    coder = crew["coder"]
    issue = make_issue()
    assert _agent(_as(client, coder), ws_repo, issue, "claim-issue").status_code == 200
    url = f"{_iss(ws_repo, issue)}/unlock"
    _as(client, owner)
    assert client.post(url, json={}).status_code == 423                      # not without force
    other_agent = crew["builder"]
    _as(client, other_agent)
    assert client.post(url, json={"force": True}).status_code == 423          # an agent can't force
    _as(client, owner)
    r = client.post(url, json={"force": True})
    assert r.status_code == 200, r.text
    h = db.query(Handoff).filter(Handoff.issue_id == issue.id).order_by(Handoff.created_at.desc()).first()
    db.refresh(h)
    assert h.status == "pending" and h.claimed_by_id is None and h.to_user_id == coder.id

    # the accountable person (a human assignee who doesn't own the repo) may force-release too; repo
    # access for these two people isn't what's under test
    import app.api.issues as issues_api
    monkeypatch.setattr(issues_api, "ensure_repo_access", lambda *a, **k: None)
    lead = make_user(user_type="human")
    issue.assignees.append(lead)
    db.flush()
    assert _agent(_as(client, coder), ws_repo, issue, "claim-handoff").status_code == 200
    stranger = make_user(user_type="human")
    _as(client, stranger)
    assert client.post(url, json={"force": True}).status_code in (403, 404, 423)   # not the owner / accountable
    _as(client, lead)
    assert client.post(url, json={"force": True}).status_code == 200
