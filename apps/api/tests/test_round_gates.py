"""Round gates: what an agent can't get past.

Found walking one ticket through a 12-phase delivery track: an agent could jump forward past a person's
check, a phase could be left without what it says it produces, ``requires`` only checked the order of
phases, and a parent issue could move to review — or be closed — with its subtasks still open.

- An agent can't skip a person's phase or one that produces something; a person can, and it's recorded.
- A phase that produces something can't be handed on until it has, in this round.
- ``requires`` = those phases were done in this round.
- A phase marked ``after_subtasks`` can't be handed to while any subtask is open; closing waits for them too.
- ``mark_dev_done`` hands to the next check, never past one.
"""
import pytest

from app.models.issue_event import IssueEvent
from tests.test_rounds_handoffs import (  # noqa: F401  (fixtures)
    MOBILE, _agent, _as, _iss, _next, _states, crew, make_agent, mobile, ws_repo,
)

AGENT = {"kind": "agent_role", "role": "developer"}
PERSON = {"kind": "person"}


def _phases(client, repo, issue, phases):
    r = client.put(f"{_iss(repo, issue)}/phases", json={"phases": phases})
    assert r.status_code == 200, r.text


def _parent(client, repo, child, parent):
    r = client.post(f"{_iss(repo, child)}/parent", json={"parent_issue_number": parent.number})
    assert r.status_code == 200, r.text


def test_an_agent_cant_skip_a_persons_check_but_a_person_can(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _as(client, owner)
    _phases(client, ws_repo, issue, [{"key": "triage", "label": "Triage", "owner": AGENT},
                                     {"key": "implement", "label": "Implement", "owner": AGENT},
                                     {"key": "signoff", "label": "Sign-off", "owner": PERSON},
                                     {"key": "deploy", "label": "Deploy", "owner": AGENT}])
    assert _agent(_as(client, crew["coder"]), ws_repo, issue, "claim-issue").status_code == 200
    r = _agent(client, ws_repo, issue, "hand-off", phase="deploy")
    assert r.status_code == 422 and "can't skip Sign-off" in r.text, r.text
    assert _agent(client, ws_repo, issue, "hand-off").status_code == 200        # → Implement, waiting for an agent

    # the accountable person may jump past it; the round shows it as skipped and the history says so
    r = _agent(_as(client, owner), ws_repo, issue, "hand-off", phase="deploy")
    assert r.status_code == 200 and r.json()["phase"] == "deploy", r.text
    n = _next(client, ws_repo, issue)
    assert _states(n) == ["done", "done", "skipped", "waiting"]
    events = db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id).all()
    assert any("skipped Sign-off" in ((e.payload or {}).get("comment") or "") for e in events)


def test_an_agent_cant_skip_a_phase_that_produces_something(client, ws_repo, mobile, crew, make_issue):
    issue = make_issue()
    assert _agent(_as(client, crew["coder"]), ws_repo, issue, "claim-issue").status_code == 200
    r = _agent(client, ws_repo, issue, "hand-off", phase="review")
    assert r.status_code == 422 and "can't skip Build APK, Device test, Review" not in r.text
    assert "can't skip Build APK" in r.text, r.text


def test_an_agent_may_still_skip_a_plain_agent_phase(client, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _as(client, owner)
    _phases(client, ws_repo, issue, [{"key": "implement", "label": "Implement", "owner": AGENT},
                                     {"key": "docs", "label": "Docs", "owner": AGENT},
                                     {"key": "review", "label": "Review", "owner": PERSON}])
    assert _agent(_as(client, crew["coder"]), ws_repo, issue, "claim-issue").status_code == 200
    r = _agent(client, ws_repo, issue, "hand-off", phase="review")
    assert r.status_code == 200, r.text


def test_a_phase_cant_be_left_without_what_it_produces(client, ws_repo, mobile, crew, make_issue):
    issue = make_issue()
    assert _agent(_as(client, crew["coder"]), ws_repo, issue, "claim-issue").status_code == 200
    assert _agent(client, ws_repo, issue, "hand-off").status_code == 200                     # → Build APK
    assert _agent(_as(client, crew["builder"]), ws_repo, issue, "claim-handoff").status_code == 200
    r = _agent(client, ws_repo, issue, "hand-off")
    assert r.status_code == 422 and "Build APK produces a apk" in r.text and "round 1" in r.text, r.text
    assert client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "apk", "url": "https://example.test/a.apk"}).status_code == 201
    assert _agent(client, ws_repo, issue, "hand-off").status_code == 200                     # → Device test

    assert _agent(_as(client, crew["tester"]), ws_repo, issue, "claim-handoff").status_code == 200
    r = _agent(client, ws_repo, issue, "hand-off")
    assert r.status_code == 422 and "passing device test check" in r.text, r.text


def test_requires_means_done_in_this_round(client, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    _as(client, owner)
    _phases(client, ws_repo, issue, [{"key": "implement", "label": "Implement", "owner": AGENT},
                                     {"key": "migrate", "label": "Migrate data", "owner": AGENT},
                                     {"key": "verify", "label": "Verify", "owner": AGENT, "requires": ["migrate"]},
                                     {"key": "review", "label": "Review", "owner": PERSON}])
    assert _agent(_as(client, crew["coder"]), ws_repo, issue, "claim-issue").status_code == 200
    r = _agent(client, ws_repo, issue, "hand-off", phase="verify")      # jumps past Migrate data
    assert r.status_code == 422 and "Verify requires Migrate data" in r.text and "round 1" in r.text, r.text
    assert _agent(client, ws_repo, issue, "hand-off").status_code == 200                     # → Migrate data
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    assert _agent(client, ws_repo, issue, "hand-off").status_code == 200                     # → Verify


def test_a_phase_that_waits_for_subtasks(client, ws_repo, mobile, crew, make_issue, owner):
    parent, sub = make_issue(), make_issue()
    _as(client, owner)
    _parent(client, ws_repo, sub, parent)
    _phases(client, ws_repo, parent, [{"key": "implement", "label": "Implement", "owner": AGENT},
                                      {"key": "review", "label": "Code review", "owner": PERSON, "after_subtasks": True}])
    assert _agent(_as(client, crew["coder"]), ws_repo, parent, "claim-issue").status_code == 200
    r = _agent(client, ws_repo, parent, "hand-off")
    assert r.status_code == 422 and "Code review waits for the subtasks" in r.text and f"#{sub.number}" in r.text, r.text
    _as(client, owner)
    assert client.patch(_iss(ws_repo, sub), json={"state": "closed"}).status_code == 200
    r = _agent(_as(client, crew["coder"]), ws_repo, parent, "hand-off")
    assert r.status_code == 200 and r.json()["phase"] == "review", r.text


def test_closing_a_parent_waits_for_its_subtasks(client, db, ws_repo, make_issue, owner):
    """Every close path runs the transition gate (PATCH, update_issue, close_work, automations). A blocked
    PATCH rolls the request back — which in this one-connection test sandbox would drop the test's rows —
    so the gate is asked directly, then the real close goes through once the subtask is closed."""
    from app.services.gate_checker import gate_checker
    parent, sub = make_issue(), make_issue()
    _as(client, owner)
    _parent(client, ws_repo, sub, parent)
    verdict = gate_checker.check_transition(parent, "closed", db)
    assert not verdict["allowed"]
    assert any(b["condition"] == "subtasks_closed" and f"#{sub.number}" in b["message"] for b in verdict["blockers"])
    assert client.patch(_iss(ws_repo, sub), json={"state": "closed"}).status_code == 200
    assert gate_checker.check_transition(parent, "closed", db)["allowed"]
    assert client.patch(_iss(ws_repo, parent), json={"state": "closed"}).status_code == 200


def test_after_subtasks_is_kept_on_a_track_and_tracks_take_up_to_20_phases(client, support_ws):
    base = f"/api/v1/workspaces/{support_ws.slug}/tracks"
    phases = [{"key": f"p{i}", "label": f"Phase {i}", "owner": AGENT} for i in range(19)]
    phases.append({"key": "review", "label": "Review", "owner": PERSON, "after_subtasks": True})
    r = client.post(base, json={"key": "long", "label": "Long", "phases": phases})
    assert r.status_code == 201, r.text
    got = next(t for t in client.get(base).json()["tracks"] if t["key"] == "long")
    assert len(got["phases"]) == 20 and got["phases"][-1].get("after_subtasks") is True
    too_many = phases + [{"key": "extra", "label": "Extra", "owner": AGENT}]
    assert client.post(base, json={"key": "longer", "label": "Longer", "phases": too_many}).status_code == 422


def test_mark_dev_done_hands_to_the_next_check(client, ws_repo, mobile, crew, make_issue):
    issue = make_issue()
    assert _agent(_as(client, crew["coder"]), ws_repo, issue, "claim-issue").status_code == 200
    r = _agent(client, ws_repo, issue, "mark-dev-done")
    assert r.status_code == 200 and r.json()["phase"] == "build", r.text      # not straight to Review
