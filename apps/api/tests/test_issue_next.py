"""Issue Details, derived (docs/issue-details-redesign.md): the stage, the owner-tagged ledger ("you
first"), the close gate, people, and the route / nudge / send-back / unblock actions.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest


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


def _next(client, repo, issue):
    r = client.get(f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{issue.number}/next")
    assert r.status_code == 200, r.text
    return r.json()


def _base(repo, issue):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{issue.number}"


def test_ready_then_routed_then_building(client, db, ws_repo, make_issue, ws_agent, owner):
    issue = make_issue()
    n = _next(client, ws_repo, issue)
    assert n["stage"]["key"] == "ready" and n["ledger"][0]["owner"]["kind"] == "nobody"
    assert {a["key"] for a in n["ledger"][0]["actions"]} == {"pick_up", "route"}
    assert n["people"]["accountable"]["username"] == owner.username
    assert ws_agent.username in {a["username"] for a in n["people"]["routable_agents"]}

    r = client.post(f"{_base(ws_repo, issue)}/next/route", json={"agent": ws_agent.username})
    assert r.status_code == 200, r.text
    assert r.json()["stage"]["key"] == "routed" and r.json()["ledger"][0]["owner"] == {"kind": "agent", "username": ws_agent.username}
    assert r.json()["people"]["agent"]["claimed"] is False

    issue.is_locked, issue.locked_by_id, issue.locked_at, issue.status = True, ws_agent.id, datetime.now(timezone.utc), "in_progress"
    db.flush()
    client.set_user(ws_agent)
    client.post(f"{_base(ws_repo, issue)}/progress", json={"summary": "wiring routes", "percent": 40})
    client.set_user(owner)
    n = _next(client, ws_repo, issue)
    assert n["stage"]["key"] == "building" and n["stage"]["owner"]["username"] == ws_agent.username
    building = next(l for l in n["ledger"] if l["kind"] == "building")
    assert "40%" in building["detail"] and {a["key"] for a in building["actions"]} == {"ask_agent", "release"}
    assert [s["state"] for s in n["stage"]["steps"]][:4] == ["done", "done", "done", "current"]


def test_question_puts_you_first(client, db, ws_repo, make_issue, ws_agent, owner):
    issue = make_issue()
    issue.is_locked, issue.locked_by_id, issue.status = True, ws_agent.id, "in_progress"
    db.flush()
    client.set_user(ws_agent)
    client.post(f"{_base(ws_repo, issue)}/questions",
                json={"question": "Tabs or modal?", "options": ["Tabs", "Modal"], "notify": owner.username})
    client.set_user(owner)
    n = _next(client, ws_repo, issue)
    assert n["stage"]["key"] == "waiting" and n["stage"]["owner"]["kind"] == "you"
    first = n["ledger"][0]
    assert first["owner"]["kind"] == "you" and first["kind"] == "answer"
    assert first["actions"][0]["options"] == ["Tabs", "Modal"]
    assert n["done"]["can_close"] is False
    assert next(i for i in n["done"]["items"] if i["key"] == "questions")["ok"] is False


def test_handoff_review_send_back_and_unblock(client, db, ws_repo, make_issue, ws_agent, owner):
    issue = make_issue()
    issue.status = "dev_done"
    db.flush()
    n = _next(client, ws_repo, issue)
    assert n["stage"]["key"] == "handoff" and n["ledger"][0]["kind"] == "review" and n["ledger"][0]["owner"]["kind"] == "you"
    r = client.post(f"{_base(ws_repo, issue)}/next/send-back", json={"reason": "tests missing"})
    assert r.status_code == 200, r.text
    db.refresh(issue)
    assert issue.status == "in_progress"
    assert any(l["kind"] == "owes_answer" for l in r.json()["ledger"]) or r.json()["stage"]["key"] in ("ready", "routed", "building")

    issue.status = "blocked"
    db.flush()
    n = _next(client, ws_repo, issue)
    assert n["stage"]["key"] == "waiting" and n["ledger"][0]["kind"] == "blocked"
    assert client.post(f"{_base(ws_repo, issue)}/next/unblock").status_code == 200
    db.refresh(issue)
    assert issue.status == "open"


def test_spec_gate_and_stuck(client, db, ws_repo, make_issue, ws_agent, owner, make_spec_doc, link_issue_doc):
    issue = make_issue()
    doc = make_spec_doc(readiness="draft")
    link_issue_doc(issue, doc)
    n = _next(client, ws_repo, issue)
    assert n["stage"]["key"] == "spec" and n["ledger"][0]["kind"] == "spec"
    assert doc.title in n["ledger"][0]["detail"]

    issue.is_locked, issue.locked_by_id, issue.status = True, ws_agent.id, "in_progress"
    issue.locked_at = datetime.now(timezone.utc) - timedelta(hours=2)
    db.flush()
    n = _next(client, ws_repo, issue)
    assert n["stage"]["key"] == "waiting" and n["ledger"][0]["kind"] == "stuck"
    assert {a["key"] for a in n["ledger"][0]["actions"]} == {"nudge", "release"}
    r = client.post(f"{_base(ws_repo, issue)}/next/nudge")
    assert r.status_code == 200 and any(l["kind"] == "owes_answer" for l in r.json()["ledger"])


def test_agents_cannot_route_and_people_only_see_agents_of_the_workspace(client, db, ws_repo, make_issue, ws_agent, make_user):
    issue = make_issue()
    stranger = make_user(user_type="agent")   # not bound to the workspace
    r = client.post(f"{_base(ws_repo, issue)}/next/route", json={"agent": stranger.username})
    assert r.status_code == 422
    client.set_user(ws_agent)
    r = client.post(f"{_base(ws_repo, issue)}/next/route", json={"agent": ws_agent.username})
    assert r.status_code in (401, 403)


def test_parent_stage_and_ledger_come_from_subtasks(client, db, ws_repo, support_ws, make_issue, make_user, owner):
    a1, a2 = make_user(user_type="agent"), make_user(user_type="agent")
    parent = make_issue()
    r = client.post(f"{_base(ws_repo, parent)}/subtasks", json={"items": [
        {"title": "API", "assignee": a1.username}, {"title": "Web", "assignee": a2.username}, {"title": "Docs"}]})
    nums = {c["title"]: c["issue_number"] for c in r.json()["created"]}
    from app.models.issue import Issue
    api = db.query(Issue).filter(Issue.repository_id == ws_repo.id, Issue.number == nums["API"]).one()
    web = db.query(Issue).filter(Issue.repository_id == ws_repo.id, Issue.number == nums["Web"]).one()
    for iss, ag in ((api, a1), (web, a2)):
        iss.is_locked, iss.locked_by_id, iss.locked_at, iss.status = True, ag.id, datetime.now(timezone.utc), "in_progress"
    db.flush()
    client.set_user(a2)
    client.post(f"{_base(ws_repo, web)}/questions", json={"question": "Modal or page?", "options": ["Modal", "Page"], "notify": owner.username})
    client.set_user(owner)

    n = _next(client, ws_repo, parent)
    assert n["stage"]["key"] == "waiting" and n["stage"]["owner"]["kind"] == "you"
    kinds = [l["kind"] for l in n["ledger"]]
    assert "ready" not in kinds and not any(a["key"] == "pick_up" for l in n["ledger"] for a in l["actions"])
    assert n["ledger"][0]["kind"] == "child_answer" and n["ledger"][0]["owner"]["kind"] == "you"
    assert f"#{nums['Web']}" in n["ledger"][0]["title"] and n["ledger"][0]["actions"][0] == {"key": "open_issue", "number": nums["Web"]}
    assert any(l["kind"] == "child_building" and l["owner"]["username"] == a1.username for l in n["ledger"])
    assert any(l["kind"] == "child_ready" and f"#{nums['Docs']}" in l["title"] for l in n["ledger"])

    # every subtask handed off → the parent's turn to review and close
    for iss in (api, web):
        iss.status, iss.is_locked = "dev_done", False
    docs = db.query(Issue).filter(Issue.repository_id == ws_repo.id, Issue.number == nums["Docs"]).one()
    docs.status = "dev_done"
    from app.models.issue import Comment
    for q in db.query(Comment).filter(Comment.issue_id == web.id, Comment.kind == "question").all():
        q.meta = {**(q.meta or {}), "status": "resolved"}
    db.flush()
    n = _next(client, ws_repo, parent)
    assert n["stage"]["key"] == "handoff" and n["ledger"][0]["kind"] == "child_review"
    assert any(l["kind"] == "review" and l["actions"][0]["key"] == "close" for l in n["ledger"])


def test_hand_to_person_or_agent(client, db, ws_repo, make_issue, ws_agent, owner, make_user):
    from app.models.repository import RepositoryMember
    bob = make_user(user_type="human")
    db.add(RepositoryMember(repository_id=ws_repo.id, user_id=bob.id))
    db.flush()
    issue = make_issue()
    url = f"{_base(ws_repo, issue)}/next/hand-to"
    n = client.post(url, json={"username": ws_agent.username}).json()
    assert n["stage"]["key"] == "routed" and n["people"]["agent"]["username"] == ws_agent.username
    assert bob.username in {p["username"] for p in n["people"]["people"]}

    n = client.post(url, json={"username": bob.username}).json()          # a person: accountable, agent cleared
    assert n["people"]["accountable"]["username"] == bob.username and n["people"]["agent"] is None
    assert n["stage"]["key"] == "ready"

    outsider = make_user(user_type="human")
    assert client.post(url, json={"username": outsider.username}).status_code == 422
    assert client.post(url, json={"username": "nobody-here"}).status_code == 422
