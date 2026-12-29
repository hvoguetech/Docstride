"""Checks (docs/agent-loop-plan.md, step 3): recording results, ACs decided by a check, the done gate
reading checks, a failed check opening the next round, the round-limit check-in and its setting.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.check import Check
from app.models.document import ACStatus
from app.models.orchestration import EventOutbox
from app.models.round import IssueRound

MOBILE = [
    {"key": "implement", "label": "Implement", "owner": {"kind": "agent_role", "role": "developer"}},
    {"key": "build", "label": "Build APK", "owner": {"kind": "agent_role", "role": "builder"}, "produces": {"artifact": "apk"}},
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
def crew(db, make_user, support_ws, ws_repo):
    from app.core.security import generate_api_key, set_user_api_key
    out = {}
    for name, role in (("coder", "developer"), ("builder", "builder"), ("tester", "tester")):
        a = make_user(user_type="agent")
        a.agent_workspace_id, a.agent_definition_key = support_ws.id, role
        set_user_api_key(a, generate_api_key())
        out[name] = a
    db.flush()
    return out


@pytest.fixture()
def mobile(client, support_ws, ws_repo):
    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/tracks", json={"key": "mobile", "label": "Mobile", "phases": MOBILE})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture()
def spec_issue(make_issue, make_spec_doc, link_issue_doc, make_section, make_ac):
    issue = make_issue()
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    acs = [make_ac(section), make_ac(section)]
    return issue, acs


def _repo(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def _iss(repo, issue):
    return f"{_repo(repo)}/issues/{issue.number}"


def _agent(client, repo, issue, verb, **body):
    return client.post(f"{_repo(repo)}/agent/{verb}", params={"issue_number": issue.number}, json=body)


def _to_device_test(client, repo, issue, crew):
    """coder implements → builder builds → tester holds the device test."""
    client.set_user(crew["coder"])
    assert _agent(client, repo, issue, "claim-issue").status_code == 200
    assert _agent(client, repo, issue, "hand-off", commit="a1b2c3d4e5").status_code == 200
    client.set_user(crew["builder"])
    assert _agent(client, repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(repo, issue)}/builds", json={"kind": "apk", "url": "https://example.test/app.apk"}).status_code == 201   # Build APK produces the apk
    assert _agent(client, repo, issue, "hand-off").status_code == 200
    client.set_user(crew["tester"])
    assert _agent(client, repo, issue, "claim-handoff").status_code == 200


def _check(client, repo, issue, **body):
    return client.post(f"{_iss(repo, issue)}/checks", json=body)


def _next(client, repo, issue):
    r = client.get(f"{_iss(repo, issue)}/next")
    assert r.status_code == 200, r.text
    return r.json()


def test_a_failed_check_opens_the_next_round(client, db, ws_repo, mobile, crew, spec_issue, owner):
    issue, (ac1, ac2) = spec_issue
    _to_device_test(client, ws_repo, issue, crew)
    r = _check(client, ws_repo, issue, kind="device_test", status="pass", commit="a1b2c3d4e5", ac=str(ac1.id))
    assert r.status_code == 201, r.text
    assert r.json()["check"]["phase"] == "device_test" and r.json()["check"]["round"] == 1
    db.refresh(ac1)
    assert ac1.status == ACStatus.met and ac1.verified_by_check_id is not None and "device test pass" in ac1.evidence

    r = _check(client, ws_repo, issue, kind="device_test", status="fail", commit="a1b2c3d4e5", ac=str(ac2.id),
               summary="Crash on Pixel 8 when signing in")
    assert r.status_code == 201, r.text
    assert r.json()["opened_round"] == 2 and r.json()["check"]["opened_round"] == 2
    db.refresh(issue)
    db.refresh(ac2)
    assert ac2.status == ACStatus.not_met and not issue.is_locked and issue.status == "in_progress"

    n = _next(client, ws_repo, issue)
    assert n["round"]["number"] == 2 and n["round"]["trigger"] == "check_failed"
    assert n["round"]["goal"] == "Device test failed on a1b2c3d: Crash on Pixel 8 when signing in"
    assert n["round"]["handoff"]["to"] == {"kind": "agent", "role": "developer", "username": crew["coder"].username,
                                           "text": crew["coder"].username}
    assert n["rounds"][0]["outcome"] == "check_failed"
    # the tester's phase can't be handed on after the fail — the round moved on
    assert _agent(client, ws_repo, issue, "hand-off").status_code == 409

    # the done gate reads checks
    client.set_user(owner)
    done = {i["key"]: i for i in _next(client, ws_repo, issue)["done"]["items"]}
    assert done["acceptance_criteria"]["label"] == "Acceptance criteria verified by a check (1/2)"
    assert done["checks"]["label"] == "Checks for round 2 pass" and done["checks"]["ok"] is False
    assert "not run in round 2 yet" in done["checks"]["detail"]
    acs = {a["id"]: a for a in _next(client, ws_repo, issue)["done"]["acceptance_criteria"]}
    assert acs[str(ac2.id)]["check"]["status"] == "fail" and acs[str(ac2.id)]["check"]["opened_round"] == 2

    # round 2: implement → build → a passing device test → the round's checks pass
    _to_device_test(client, ws_repo, issue, crew)
    assert _check(client, ws_repo, issue, kind="device_test", status="pass", ac=str(ac2.id)).status_code == 201
    client.set_user(owner)
    done = {i["key"]: i for i in _next(client, ws_repo, issue)["done"]["items"]}
    assert done["checks"]["ok"] is True and done["acceptance_criteria"]["ok"] is True


def test_round_limit_check_in(client, db, support_ws, ws_repo, mobile, crew, spec_issue, owner):
    issue, (ac1, _ac2) = spec_issue
    r = client.patch(f"/api/v1/workspaces/{support_ws.slug}/tracks/settings", json={"round_check_in_after": 1})
    assert r.status_code == 200 and r.json()["round_check_in_after"] == 1
    _to_device_test(client, ws_repo, issue, crew)
    r = _check(client, ws_repo, issue, kind="device_test", status="fail", summary="Crash on Pixel 8")
    assert r.status_code == 201 and r.json()["check_in"] is True, r.text
    db.refresh(issue)
    assert issue.status == "waiting" and not issue.is_locked

    client.set_user(owner)
    n = _next(client, ws_repo, issue)
    assert n["round"]["number"] == 1 and [s["state"] for s in n["round"]["steps"]] == ["done", "done", "failed", "pending"]
    line = n["ledger"][0]
    assert line["kind"] == "check_in" and line["owner"]["kind"] == "you"
    assert line["title"] == "Device test failed in round 1 — start round 2?"
    assert [a["key"] for a in line["actions"]] == ["continue_round", "send_back"]
    assert "after 1 rounds this workspace asks a person" in line["detail"]

    client.set_user(crew["coder"])
    assert client.post(f"{_iss(ws_repo, issue)}/rounds/continue").status_code == 403
    client.set_user(owner)
    r = client.post(f"{_iss(ws_repo, issue)}/rounds/continue")
    assert r.status_code == 200, r.text
    assert r.json()["round"]["number"] == 2 and r.json()["round"]["trigger"] == "check_failed"
    assert r.json()["round"]["handoff"]["to"]["username"] == crew["coder"].username
    assert db.query(Check).filter(Check.issue_id == issue.id).one().opened_round.number == 2
    again = client.post(f"{_iss(ws_repo, issue)}/rounds/continue")        # the second person to click
    assert again.status_code == 409
    assert again.json()["detail"] == f"Someone already started the next round on #{issue.number}."


def test_send_back_answers_a_check_in(client, db, support_ws, ws_repo, mobile, crew, spec_issue, owner):
    issue, _acs = spec_issue
    client.patch(f"/api/v1/workspaces/{support_ws.slug}/tracks/settings", json={"round_check_in_after": 1})
    _to_device_test(client, ws_repo, issue, crew)
    _check(client, ws_repo, issue, kind="device_test", status="fail")
    client.set_user(owner)
    r = client.post(f"{_iss(ws_repo, issue)}/next/send-back", json={"reason": "Try the token refresh fix instead"})
    assert r.status_code == 200, r.text
    assert r.json()["round"]["number"] == 2 and r.json()["round"]["goal"] == "Try the token refresh fix instead"


def test_round_setting_rules(client, support_ws, ws_repo, mobile, crew, owner):
    base = f"/api/v1/workspaces/{support_ws.slug}/tracks"
    assert client.get(base).json()["round_check_in_after"] == 3
    assert client.patch(f"{base}/settings", json={"round_check_in_after": 25}).status_code == 422
    assert client.patch(f"{base}/settings", json={"round_check_in_after": 0}).json()["round_check_in_after"] == 0
    client.set_user(crew["tester"])
    assert client.patch(f"{base}/settings", json={"round_check_in_after": 5}).status_code == 403


def test_never_ask_and_errors_dont_go_round(client, db, support_ws, ws_repo, mobile, crew, make_issue, owner):
    client.patch(f"/api/v1/workspaces/{support_ws.slug}/tracks/settings", json={"round_check_in_after": 0})
    issue = make_issue()
    _to_device_test(client, ws_repo, issue, crew)
    r = _check(client, ws_repo, issue, kind="device_test", status="error", summary="device farm down")
    assert r.status_code == 201 and "opened_round" not in r.json()
    for n in (2, 3, 4):     # no limit: every fail goes round again
        assert _check(client, ws_repo, issue, kind="device_test", status="fail").json()["opened_round"] == n
        _to_device_test(client, ws_repo, issue, crew)
    assert db.query(IssueRound).filter(IssueRound.issue_id == issue.id).count() == 4


def test_check_validation_and_events(client, db, ws_repo, mobile, crew, spec_issue, owner):
    issue, _acs = spec_issue
    assert _check(client, ws_repo, issue, kind="device_test", status="maybe").status_code == 422
    assert _check(client, ws_repo, issue, kind="Device Test", status="pass").status_code == 422
    assert _check(client, ws_repo, issue, kind="lint", status="pass", ac="AC-99").status_code == 422
    r = _check(client, ws_repo, issue, kind="lint", status="pass", commit="feedbeef")   # no round yet: just recorded
    assert r.status_code == 201 and r.json()["check"]["round"] is None and r.json()["check"]["target_text"] == "feedbee"
    listed = client.get(f"{_iss(ws_repo, issue)}/checks").json()["checks"]
    assert [c["kind"] for c in listed] == ["lint"]
    assert "check_recorded" in {e.event_type for e in db.query(EventOutbox).all()}


# ── failures that arrive after the round moved on (concurrency) ────────────────
# Two failing checks from one test run land at the same moment. The issue lock runs them one after the
# other, so the second one finds the next round already open; it's kept, but mustn't open yet another round.

def _rounds(db, issue):
    return [(r.number, r.outcome) for r in
            db.query(IssueRound).filter(IssueRound.issue_id == issue.id).order_by(IssueRound.number).all()]


def test_a_late_failure_doesnt_open_another_round(client, db, support_ws, ws_repo, mobile, crew, make_issue, owner):
    client.patch(f"/api/v1/workspaces/{support_ws.slug}/tracks/settings", json={"round_check_in_after": 0})
    issue = make_issue()
    _to_device_test(client, ws_repo, issue, crew)
    assert _check(client, ws_repo, issue, kind="device_test", status="fail", summary="crash 1").json()["opened_round"] == 2
    r = _check(client, ws_repo, issue, kind="device_test", status="fail", summary="crash 2")   # same run, a moment later
    assert r.status_code == 201, r.text
    assert "opened_round" not in r.json() and r.json()["check"]["round"] == 2
    assert _rounds(db, issue) == [(1, "check_failed"), (2, None)]
    # round 2 then reaches its device test: a failure there goes round again as usual
    _to_device_test(client, ws_repo, issue, crew)
    assert _check(client, ws_repo, issue, kind="device_test", status="fail").json()["opened_round"] == 3


def test_a_check_on_an_earlier_build_stays_with_its_round(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-issue").status_code == 200
    assert _agent(client, ws_repo, issue, "hand-off", commit="a1b2c3d4e5").status_code == 200
    client.set_user(crew["builder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    b = client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "preview_url", "url": "https://r1.preview.demo.app/"})
    assert b.status_code == 201, b.text
    assert client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "apk", "url": "https://example.test/app.apk"}).status_code == 201
    assert _agent(client, ws_repo, issue, "hand-off").status_code == 200
    client.set_user(crew["tester"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    assert _check(client, ws_repo, issue, kind="device_test", status="fail").json()["opened_round"] == 2
    r = _check(client, ws_repo, issue, kind="device_test", status="fail", artifact_id=b.json()["id"], summary="also on login")
    assert r.status_code == 201, r.text
    assert "opened_round" not in r.json() and r.json()["check"]["round"] == 1 and r.json()["check"]["phase"] == "device_test"
    assert _rounds(db, issue) == [(1, "check_failed"), (2, None)]


def test_a_second_failure_at_the_limit_asks_once(client, db, support_ws, ws_repo, mobile, crew, make_issue, owner):
    from app.models.round import Handoff
    client.patch(f"/api/v1/workspaces/{support_ws.slug}/tracks/settings", json={"round_check_in_after": 1})
    issue = make_issue()
    _to_device_test(client, ws_repo, issue, crew)
    assert _check(client, ws_repo, issue, kind="device_test", status="fail").json()["check_in"] is True
    r = _check(client, ws_repo, issue, kind="device_test", status="fail", summary="again")
    assert r.status_code == 201 and "check_in" not in r.json(), r.text
    asks = [h for h in db.query(Handoff).filter(Handoff.issue_id == issue.id).all() if (h.result or {}).get("check_in")]
    assert len(asks) == 1 and asks[0].status == "pending"
    assert _rounds(db, issue) == [(1, None)]
