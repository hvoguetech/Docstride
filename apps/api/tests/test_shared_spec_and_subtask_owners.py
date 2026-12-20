"""Work split across components (subtasks of one PRD): a spec shared by sibling issues stays claimable
after the first claim and is only done when the last sibling closes; each subtask lane names its own
person; a person's answer to an agent's question on an issue becomes a Decision linked to that issue.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.models.issue import Issue, IssueState


def _base(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}"


def _claim(client, repo, issue):
    return client.post(f"{_base(repo)}/agent/claim-issue", params={"issue_number": issue.number},
                       json={"agent_name": "claude"})


# ── a spec shared by sibling issues ─────────────────────────────────────────────────


def test_second_issue_sharing_an_approved_spec_can_still_be_claimed(
    client, db, repo, make_user, make_issue, make_spec_doc, link_issue_doc
):
    backend, app_agent = make_user(user_type="agent"), make_user(user_type="agent")
    a, b = make_issue(), make_issue()
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(a, doc)
    link_issue_doc(b, doc)

    client.set_user(backend)
    assert _claim(client, repo, a).status_code == 200
    db.refresh(doc)
    assert doc.readiness == "in_progress"

    client.set_user(app_agent)
    r = _claim(client, repo, b)
    assert r.status_code == 200, r.text
    db.refresh(b)
    assert b.locked_by_id == app_agent.id


def test_sibling_waiting_in_the_queue_is_listed_after_the_first_claim(
    client, db, repo, make_user, make_issue, make_spec_doc, link_issue_doc
):
    first, second = make_user(user_type="agent"), make_user(user_type="agent")
    a, b = make_issue(), make_issue()
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(a, doc)
    link_issue_doc(b, doc)
    client.set_user(first)
    assert _claim(client, repo, a).status_code == 200

    client.set_user(second)
    queue = client.get(f"{_base(repo)}/tasks/queue").json()["tasks"]
    assert any(t["issue_number"] == b.number for t in queue)


def test_shared_spec_still_needs_approval_and_lock(
    client, db, repo, agent_user, make_issue, make_spec_doc, link_issue_doc
):
    """Widening the gate to in_progress must not let an unlocked or unapproved spec through."""
    client.set_user(agent_user)
    unlocked = make_issue()
    link_issue_doc(unlocked, make_spec_doc(readiness="in_progress", is_locked=False))
    assert _claim(client, repo, unlocked).status_code == 423
    rework = make_issue()
    link_issue_doc(rework, make_spec_doc(readiness="needs_rework", is_locked=True))
    assert _claim(client, repo, rework).status_code == 423
    finished = make_issue()
    link_issue_doc(finished, make_spec_doc(readiness="done", is_locked=True))
    assert _claim(client, repo, finished).status_code == 423


def test_shared_spec_is_done_only_when_the_last_open_sibling_closes(db, make_issue, make_spec_doc, link_issue_doc):
    from app.services.gate_checker import gate_checker
    a, b = make_issue(), make_issue()
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    link_issue_doc(a, doc)
    link_issue_doc(b, doc)

    assert gate_checker.advance_specs_to_done(a, db) == []          # b is still open
    assert doc.readiness == "in_progress"

    a.state = IssueState.CLOSED
    db.flush()
    assert gate_checker.advance_specs_to_done(b, db) == [doc]       # b was the last one
    assert doc.readiness == "done"


def test_spec_not_shared_still_goes_done_on_close(db, make_issue, make_spec_doc, link_issue_doc):
    from app.services.gate_checker import gate_checker
    only = make_issue()
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    link_issue_doc(only, doc)
    assert gate_checker.advance_specs_to_done(only, db) == [doc]
    assert doc.readiness == "done"


# ── each subtask names its own person ────────────────────────────────────────────────


@pytest.fixture()
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _issue(db, repo, number):
    return db.query(Issue).filter(Issue.repository_id == repo.id, Issue.number == number).one()


def test_lanes_and_parent_ledger_name_the_subtasks_own_people(client, db, ws_repo, make_issue, make_user, owner):
    """Parent accountable = owner. The Android subtask is owned by prince and its agent's question
    names prince, so the parent must say it's waiting on prince — not on the parent's owner."""
    from app.models.repository import RepositoryMember
    prince, asif = make_user(user_type="human"), make_user(user_type="human")
    app_agent, be_agent = make_user(user_type="agent"), make_user(user_type="agent")
    for u in (prince, asif):
        db.add(RepositoryMember(repository_id=ws_repo.id, user_id=u.id))
    db.flush()
    parent = make_issue()
    r = client.post(f"{_base(ws_repo)}/issues/{parent.number}/subtasks", json={"items": [
        {"title": "Android", "assignee": prince.username}, {"title": "Backend", "assignee": asif.username}]})
    assert r.status_code == 201, r.text
    nums = {c["title"]: c["issue_number"] for c in r.json()["created"]}
    android, backend = _issue(db, ws_repo, nums["Android"]), _issue(db, ws_repo, nums["Backend"])
    now = datetime.now(timezone.utc)
    android.is_locked, android.locked_by_id, android.locked_at, android.status = True, app_agent.id, now, "in_progress"
    backend.status = "dev_done"
    db.flush()
    client.set_user(app_agent)
    q = client.post(f"{_base(ws_repo)}/issues/{android.number}/questions",
                    json={"question": "Who builds the push deep link?", "options": ["This ticket", "STA-151"],
                          "notify": prince.username})
    assert q.status_code in (200, 201), q.text

    client.set_user(owner)
    lanes = {l["title"]: l for l in client.get(f"{_base(ws_repo)}/issues/{parent.number}/team").json()["lanes"]}
    assert lanes["Android"]["owner"]["username"] == prince.username
    assert lanes["Android"]["waiting_on"] == prince.username
    assert lanes["Android"]["agent"]["username"] == app_agent.username
    assert lanes["Backend"]["owner"]["username"] == asif.username and lanes["Backend"]["waiting_on"] is None

    n = client.get(f"{_base(ws_repo)}/issues/{parent.number}/next").json()
    assert n["stage"]["key"] == "waiting" and n["stage"]["owner"]["username"] == prince.username
    answer = next(l for l in n["ledger"] if l["kind"] == "child_answer")
    assert answer["owner"]["username"] == prince.username and prince.username in answer["title"]
    review = next(l for l in n["ledger"] if l["kind"] == "child_review")
    assert review["owner"]["username"] == asif.username


def test_lane_without_a_person_falls_back_to_the_parents_accountable_person(
    client, db, ws_repo, make_issue, make_user, owner
):
    agent = make_user(user_type="agent")
    parent = make_issue()
    r = client.post(f"{_base(ws_repo)}/issues/{parent.number}/subtasks", json={"items": [
        {"title": "Docs", "assignee": agent.username}]})
    child = _issue(db, ws_repo, r.json()["created"][0]["issue_number"])
    child.status = "dev_done"
    db.flush()
    lane = client.get(f"{_base(ws_repo)}/issues/{parent.number}/team").json()["lanes"][0]
    assert lane["owner"] is None
    n = client.get(f"{_base(ws_repo)}/issues/{parent.number}/next").json()
    review = next(l for l in n["ledger"] if l["kind"] == "child_review")
    assert review["owner"]["kind"] == "you"          # the client is the owner = parent's accountable person


# ── an answer on an issue is a Decision linked to the issue ───────────────────────────


def test_answering_an_agents_question_records_a_decision_on_the_issue(client, db, repo, make_issue, agent_user, owner):
    from app.models.decision import Decision
    issue = make_issue()
    issue.is_locked, issue.locked_by_id, issue.status = True, agent_user.id, "in_progress"
    db.flush()
    client.set_user(agent_user)
    q = client.post(f"{_base(repo)}/issues/{issue.number}/questions",
                    json={"question": "Who adds the 24-hour reopen limit?",
                          "options": ["This ticket", "STA-151 follow-up", "No limit"], "notify": owner.username})
    assert q.status_code in (200, 201), q.text
    qid = (q.json().get("question") or q.json().get("questions", [{}])[0])["id"]

    client.set_user(owner)
    r = client.post(f"{_base(repo)}/issues/{issue.number}/questions/{qid}/answer",
                    json={"choice": "STA-151 follow-up", "text": "Prince to link the commit by 15 Dec"})
    assert r.status_code == 201, r.text

    d = db.query(Decision).filter(Decision.source == "issue_question", Decision.source_ref == qid).one()
    assert d.issue_id == issue.id and d.repository_id == repo.id
    assert d.status == "decided" and d.decided_by == owner.id and d.owner_id == owner.id
    assert d.chosen == {"labels": ["STA-151 follow-up"], "notes": "Prince to link the commit by 15 Dec"}
    assert [o["label"] for o in d.options] == ["This ticket", "STA-151 follow-up", "No limit"]

    listed = client.get("/api/v1/decisions", params={"issue_id": str(issue.id)}).json()
    assert [x["id"] for x in listed] == [str(d.id)] and listed[0]["issue_id"] == str(issue.id)


def test_free_text_answer_and_person_to_agent_questions(client, db, repo, make_issue, agent_user, owner):
    from app.models.decision import Decision
    issue = make_issue()
    issue.is_locked, issue.locked_by_id, issue.status = True, agent_user.id, "in_progress"
    db.flush()
    client.set_user(agent_user)
    q = client.post(f"{_base(repo)}/issues/{issue.number}/questions", json={"question": "Anything else?"})
    qid = (q.json().get("question") or q.json().get("questions", [{}])[0])["id"]
    client.set_user(owner)
    assert client.post(f"{_base(repo)}/issues/{issue.number}/questions/{qid}/answer",
                       json={"text": "Keep the copy as is"}).status_code == 201
    d = db.query(Decision).filter(Decision.source == "issue_question", Decision.source_ref == qid).one()
    assert d.chosen == {"labels": [], "other": "Keep the copy as is"} and d.options is None

    # A person asking the agent is not a decision.
    ask = client.post(f"{_base(repo)}/issues/{issue.number}/questions", json={"question": "Status?", "to": "agent"})
    aid = (ask.json().get("question") or ask.json().get("questions", [{}])[0])["id"]
    client.set_user(agent_user)
    assert client.post(f"{_base(repo)}/issues/{issue.number}/questions/{aid}/answer",
                       json={"text": "Halfway"}).status_code == 201
    assert db.query(Decision).filter(Decision.source_ref == aid).count() == 0
