"""Feedback items (docs/agent-loop-plan.md, step 5): giving feedback about a build / AC / file / the issue,
addressing it with what resolved it, the agent rules (no dropping a blocker), a person reopening it,
"3 of 4 addressed · 1 blocker open", the done gate, a send-back as a blocker, get_feedback's items and the
old mark_feedback_addressed.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.feedback import FeedbackItem
from app.models.issue import Comment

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
    for i, ac in enumerate(acs, 1):
        ac.ref = f"AC-{i}"
    return issue, acs


def _repo(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def _iss(repo, issue):
    return f"{_repo(repo)}/issues/{issue.number}"


def _agent(client, repo, issue, verb, **body):
    return client.post(f"{_repo(repo)}/agent/{verb}", params={"issue_number": issue.number}, json=body)


def _gate(client, repo, issue):
    items = client.get(f"{_iss(repo, issue)}/next").json()["done"]["items"]
    return next((i for i in items if i["key"] == "feedback_blockers"), None)


def test_give_and_address_feedback(client, db, ws_repo, mobile, crew, spec_issue, owner):
    issue, acs = spec_issue
    base = f"{_iss(ws_repo, issue)}/feedback-items"
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-issue").status_code == 200   # round 1

    # a person gives feedback about an AC, a file + line, and the issue in general
    client.set_user(owner)
    r = client.post(base, json={"body": "The button should say “Continue with Google”", "ac": "AC-1"})
    assert r.status_code == 201, r.text
    should = r.json()["item"]
    assert should["severity"] == "should" and should["status"] == "open" and should["round"] == 1
    assert should["about"] == {"kind": "ac", "ac_id": str(acs[0].id), "ac_ref": "AC-1", "text": "AC-1"}
    nit = client.post(base, json={"body": "Typo in the error toast", "severity": "nit", "file": "src/auth/google.ts",
                                  "line": 42}).json()["item"]
    assert nit["about"]["text"] == "src/auth/google.ts:42"
    blocker = client.post(base, json={"body": "Crash on Pixel 8 with a work account", "severity": "blocker"}).json()
    assert blocker["summary"]["text"] == "0 of 3 addressed · 1 blocker open"
    blocker = blocker["item"]
    assert blocker["about"]["text"] == "general"

    # validation
    assert client.post(base, json={"body": "x", "severity": "urgent"}).status_code == 422
    assert client.post(base, json={"body": "   "}).status_code == 422
    assert client.post(base, json={"body": "x", "ac": "AC-9"}).status_code == 422
    assert client.post(base, json={"body": "x", "artifact_id": "00000000-0000-0000-0000-000000000000"}).status_code == 422

    # the blocker is on the done gate
    g = _gate(client, ws_repo, issue)
    assert g["ok"] is False and "Crash on Pixel 8" in g["detail"]

    # the listing: open first (blocker on top), the summary, what a remark can point at
    lst = client.get(base).json()
    assert [i["id"] for i in lst["items"]][0] == blocker["id"]
    assert {c["ref"] for c in lst["about_options"]["criteria"]} == {"AC-1", "AC-2"}

    # the coder sees the open items in get_feedback and addresses them
    client.set_user(crew["coder"])
    fb = client.get(f"{_iss(ws_repo, issue)}/feedback").json()
    assert {i["id"] for i in fb["feedback_items"]} == {should["id"], nit["id"], blocker["id"]}
    assert fb["feedback_summary"]["blockers_open"] == 1
    r = client.post(f"{base}/{should['id']}/address", json={"commit": "a1b2c3d4e5", "pr": 14})
    assert r.status_code == 200, r.text
    done = r.json()["item"]
    assert done["status"] == "addressed" and done["addressed_in_round"] == 1
    assert done["addressed_by"]["username"] == crew["coder"].username
    assert done["resolved_by"] == {"commit": "a1b2c3d4e5", "pr": 14}
    # agents: won't fix needs a reason, and a blocker can't be dropped
    assert client.post(f"{base}/{nit['id']}/address", json={"status": "wont_fix"}).status_code == 422
    r = client.post(f"{base}/{nit['id']}/address", json={"status": "wont_fix", "note": "out of scope — follow-up #19"})
    assert r.status_code == 200 and r.json()["item"]["status_label"] == "won't fix"
    assert client.post(f"{base}/{blocker['id']}/address", json={"status": "wont_fix", "note": "can't repro"}).status_code == 403
    assert client.patch(f"{base}/{should['id']}", json={"status": "open"}).status_code == 403   # people only
    r = client.post(f"{base}/{blocker['id']}/address", json={"commit": "8d3b6e0a51"})
    assert r.json()["summary"]["text"] == "3 of 3 addressed"
    g = _gate(client, ws_repo, issue)
    assert g["ok"] is True and g["detail"] == "Addressed"
    assert client.get(f"{_iss(ws_repo, issue)}/feedback").json()["feedback_items"] == []

    # a person reopens one (needs more) and raises another's severity
    client.set_user(owner)
    r = client.patch(f"{base}/{should['id']}", json={"status": "open", "note": "Still says “Sign in”"})
    assert r.status_code == 200 and r.json()["item"]["status"] == "needs_more"
    r = client.patch(f"{base}/{should['id']}", json={"severity": "blocker"})
    assert r.json()["summary"]["text"] == "2 of 3 addressed · 1 blocker open"
    assert client.patch(f"{base}/{should['id']}", json={"severity": "huge"}).status_code == 422
    # people may close a blocker themselves
    r = client.patch(f"{base}/{should['id']}", json={"status": "wont_fix"})
    assert r.status_code == 200 and r.json()["item"]["status"] == "wont_fix"
    kinds = {e for (e,) in db.execute(
        __import__("sqlalchemy").text("select event_type from issue_events where issue_id = :i"), {"i": issue.id})}
    assert {"feedback_added", "feedback_addressed", "feedback_updated"} <= kinds


def test_feedback_about_a_build(client, db, ws_repo, mobile, crew, make_issue, owner):
    from tests.test_builds import _upload
    issue = make_issue()
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-issue").status_code == 200
    assert _agent(client, ws_repo, issue, "hand-off", commit="a1b2c3d4e5").status_code == 200
    client.set_user(crew["builder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    up = _upload(db, ws_repo, issue, crew["builder"])
    assert client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "apk", "artifact_id": str(up.id)}).status_code == 201
    r = client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "preview_url", "url": "https://pr-1.preview.example.dev"})
    assert r.status_code == 201, r.text
    preview = r.json()["id"]
    assert _agent(client, ws_repo, issue, "hand-off", artifact_id=str(up.id)).status_code == 200
    # the tester gives feedback about the build
    client.set_user(crew["tester"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    r = client.post(f"{_iss(ws_repo, issue)}/feedback-items",
                    json={"body": "The splash screen flickers", "severity": "nit", "artifact_id": str(up.id)})
    assert r.status_code == 201, r.text
    assert r.json()["item"]["about"]["text"] == "APK build #1"
    assert r.json()["item"]["author"]["type"] == "agent"
    client.set_user(owner)
    opts = client.get(f"{_iss(ws_repo, issue)}/feedback-items").json()["about_options"]
    # a binary is named by its build number; a preview link or a report by its kind and round
    assert sorted((b["id"], b["text"]) for b in opts["builds"]) == sorted([(str(up.id), "APK build #1"),
                                                                           (preview, "Preview (round 1)")])


def test_send_back_is_a_blocker(client, db, ws_repo, mobile, crew, make_issue, owner):
    issue = make_issue()
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-issue").status_code == 200
    assert _agent(client, ws_repo, issue, "hand-off", commit="a1b2c3d4e5").status_code == 200
    client.set_user(crew["builder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(ws_repo, issue)}/builds", json={"kind": "apk", "url": "https://example.test/app.apk"}).status_code == 201   # Build APK produces the apk
    assert _agent(client, ws_repo, issue, "hand-off").status_code == 200
    client.set_user(crew["tester"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    assert client.post(f"{_iss(ws_repo, issue)}/checks", json={"kind": "device_test", "status": "pass"}).status_code == 201   # Device test produces a passing check
    assert _agent(client, ws_repo, issue, "hand-off", note="passed").status_code == 200
    client.set_user(owner)
    r = client.post(f"{_iss(ws_repo, issue)}/next/send-back", json={"reason": "Login crashes on Android 14"})
    assert r.status_code == 200, r.text
    it = db.query(FeedbackItem).filter(FeedbackItem.issue_id == issue.id).one()
    assert it.severity == "blocker" and it.status == "open" and it.round.number == 1 and it.comment_id is not None
    assert db.get(Comment, it.comment_id).body == "Sent back for changes: Login crashes on Android 14"
    nxt = client.get(f"{_iss(ws_repo, issue)}/next").json()
    g = next(i for i in nxt["done"]["items"] if i["key"] == "feedback_blockers")
    assert g["ok"] is False and nxt["done"]["can_close"] is False
    # the coder answers the send-back question in round 2 → the blocker is addressed, in round 2
    client.set_user(crew["coder"])
    assert _agent(client, ws_repo, issue, "claim-handoff").status_code == 200
    r = client.post(f"{_iss(ws_repo, issue)}/questions/{it.comment_id}/answer", json={"text": "Fixed the token refresh"})
    assert r.status_code in (200, 201), r.text
    db.refresh(it)
    assert it.status == "addressed" and it.addressed_in_round.number == 2
    assert it.addressed_by_id == crew["coder"].id and it.resolved_by == {"note": "Fixed the token refresh"}


def test_mark_feedback_addressed_makes_an_item(client, db, ws_repo, make_issue, owner, agent_user):
    issue = make_issue()
    c = Comment(issue_id=issue.id, author_id=owner.id, body="Please log the OAuth error code", kind="comment")
    db.add(c)
    db.flush()
    client.set_user(agent_user)
    r = client.post(f"{_iss(ws_repo, issue)}/feedback/{c.id}/addressed", json={"note": "Logged in #3f2a"})
    assert r.status_code == 200, r.text
    assert r.json()["addressed_at"]
    it = db.query(FeedbackItem).filter(FeedbackItem.comment_id == c.id).one()
    assert (it.severity, it.status, it.body) == ("should", "addressed", "Please log the OAuth error code")
    assert it.author_id == owner.id and it.addressed_by_id == agent_user.id
    # marking again doesn't make a second item
    assert client.post(f"{_iss(ws_repo, issue)}/feedback/{c.id}/addressed", json={}).status_code == 200
    assert db.query(FeedbackItem).filter(FeedbackItem.comment_id == c.id).count() == 1
    lst = client.get(f"{_iss(ws_repo, issue)}/feedback-items").json()
    assert lst["summary"]["text"] == "1 of 1 addressed"
    assert _gate(client, ws_repo, issue) is None   # no blockers, no gate row


def test_feedback_tools_are_mapped():
    from app.models.agent_role import BUILTIN_ROLES
    from app.services import ros_tools
    assert ros_tools.resolve_tool("POST", "/api/v1/repos/{o}/{r}/issues/{n}/feedback-items") == "add_feedback"
    assert ros_tools.resolve_tool("POST", "/api/v1/repos/{o}/{r}/issues/{n}/feedback-items/{i}/address") == "address_feedback"
    assert ros_tools.resolve_tool("GET", "/api/v1/repos/{o}/{r}/issues/{n}/feedback-items") == "get_feedback"
    assert ros_tools.resolve_tool("PATCH", "/api/v1/repos/{o}/{r}/issues/{n}/feedback-items/{i}") is None   # people only
    for role in ("developer", "builder", "tester"):
        assert "address_feedback" in BUILTIN_ROLES[role]["capabilities"], role
    assert "add_feedback" in BUILTIN_ROLES["tester"]["capabilities"]
    assert "add_feedback" not in BUILTIN_ROLES["developer"]["capabilities"]
