"""Friendlier messages for the second person (docs/agent-loop-plan.md, closing the remaining gaps — step 6).

When two people act on the same issue the second one gets a 409 — the same status as before, but the message now
says what happened and who has the issue, instead of describing the state the issue is no longer in. (The
"already started the next round" message is asserted in test_checks.py beside the check-in flow it belongs to;
"already handled this spec change" in test_spec_change.py.)

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.issue import IssueState
from app.services import issue_next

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


def _repo(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def _iss(repo, issue):
    return f"{_repo(repo)}/issues/{issue.number}"


def _agent(client, repo, issue, verb, **body):
    return client.post(f"{_repo(repo)}/agent/{verb}", params={"issue_number": issue.number}, json=body)


@pytest.fixture()
def in_review(client, db, ws_repo, mobile, crew, make_issue, owner):
    """Round 1 finished by the agents and waiting for a person's review."""
    issue = make_issue()
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-issue").status_code == 200
    assert _agent(client, ws_repo, issue, "hand-off", commit="a1b2c3d4e5").status_code == 200
    client.set_user(crew["builder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    assert _agent(client, ws_repo, issue, "hand-off").status_code == 200
    client.set_user(crew["tester"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    assert _agent(client, ws_repo, issue, "hand-off", note="passed").status_code == 200
    client.set_user(owner)
    return issue


def _send_back(client, repo, issue, reason="Login crashes on Android 14"):
    return client.post(f"{_iss(repo, issue)}/next/send-back", json={"reason": reason})


# ── send back ──────────────────────────────────────────────────────────────────────────


def test_a_second_send_back_says_who_has_the_issue_now(client, db, ws_repo, in_review, crew, owner, make_user):
    assert _send_back(client, ws_repo, in_review).status_code == 200          # the first person
    client.set_user(make_user())
    r = _send_back(client, ws_repo, in_review)                                # the second, a moment later
    assert r.status_code == 409
    assert r.json()["detail"] == f"This issue isn't waiting for review any more. It is with {crew['coder'].username} now."


def test_the_message_names_whoever_holds_it_even_after_they_start_work(client, db, ws_repo, in_review, crew, owner):
    assert _send_back(client, ws_repo, in_review).status_code == 200
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, in_review, "claim-handoff").status_code == 200   # the coder takes round 2
    client.set_user(owner)
    r = _send_back(client, ws_repo, in_review)
    assert r.status_code == 409
    assert r.json()["detail"] == f"This issue isn't waiting for review any more. It is with {crew['coder'].username} now."


def test_where_it_is_covers_a_closed_issue_and_one_nobody_holds(db, ws_repo, make_issue):
    issue = make_issue()                                                       # no round, nobody holds it
    assert issue_next._where_it_is(db, issue, ws_repo) == "Someone already moved it on."
    issue.state = IssueState.CLOSED
    db.flush()
    assert issue_next._where_it_is(db, issue, ws_repo) == "It is closed."


def test_a_send_back_that_isnt_a_conflict_is_unchanged(client, db, ws_repo, in_review, owner):
    """The reason is still required (422), and a first send-back still works — only the 409 text moved."""
    assert _send_back(client, ws_repo, in_review, reason="  ").status_code == 422
    assert _send_back(client, ws_repo, in_review).status_code == 200


# ── unblock ────────────────────────────────────────────────────────────────────────────


def test_a_second_unblock_says_someone_already_did(client, db, ws_repo, make_issue, owner, make_user):
    issue = make_issue()
    issue.status = "blocked"
    db.flush()
    assert client.post(f"{_iss(ws_repo, issue)}/next/unblock").status_code == 200
    client.set_user(make_user())
    r = client.post(f"{_iss(ws_repo, issue)}/next/unblock")
    assert r.status_code == 409
    assert r.json()["detail"] == "Someone already unblocked this issue."


# ── nudge ──────────────────────────────────────────────────────────────────────────────


def test_nudging_an_issue_no_agent_holds_says_nobody_is_working_on_it(client, db, ws_repo, make_issue, owner):
    issue = make_issue()
    r = client.post(f"{_iss(ws_repo, issue)}/next/nudge")
    assert r.status_code == 409
    assert r.json()["detail"] == "No agent is working on this right now."
