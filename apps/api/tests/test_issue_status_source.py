"""Who set an issue's status (services/issue_status.py): a person (person icon), an agent or the workflow
(robot icon) — and a custom status a person chose isn't overwritten by agent or workflow moves.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.issue import IssueState
from app.models.issue_event import IssueEvent
from app.services import issue_status


@pytest.fixture()
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _iss(repo, issue):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{issue.number}"


def _statuses(repo, tail=""):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/statuses{tail}"


def test_a_person_picking_a_status_is_recorded_as_person(client, ws_repo, make_issue, owner):
    issue = make_issue()
    r = client.patch(_iss(ws_repo, issue), json={"status": "in_progress"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status_source"] == "person"
    assert body["status_set_by"] == owner.username
    assert body["status_set_at"]
    got = client.get(_iss(ws_repo, issue)).json()
    assert got["status_source"] == "person"


def test_closing_and_reopening_by_a_person_is_person(client, ws_repo, make_issue):
    issue = make_issue()
    assert client.patch(_iss(ws_repo, issue), json={"state": "closed"}).json()["status_source"] == "person"
    r = client.patch(_iss(ws_repo, issue), json={"state": "open"}).json()
    assert (r["status"], r["status_source"]) == ("open", "person")


def test_an_agent_setting_the_status_is_agent(client, ws_repo, make_issue, agent_user):
    issue = make_issue()
    client.set_user(agent_user)
    r = client.patch(_iss(ws_repo, issue), json={"status": "blocked"})
    assert r.status_code == 200, r.text
    assert (r.json()["status_source"], r.json()["status_set_by"]) == ("agent", agent_user.username)


def test_workflow_moves_are_auto_or_agent(db, make_issue, owner, agent_user):
    issue = make_issue()
    assert issue_status.set_status(db, issue, "in_progress", note="Picked up by alice")
    assert (issue.status_source, issue.status_set_by_id, issue.status_note) == ("auto", None, "Picked up by alice")
    assert issue_status.set_status(db, issue, "dev_done", actor=owner, note="Handed off for review")
    assert issue.status_source == "auto"           # a person's hand-off moves it, they didn't pick it
    assert issue_status.set_status(db, issue, "waiting", actor=agent_user)
    assert issue.status_source == "agent"
    ev = db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id,
                                     IssueEvent.event_type == "status_changed").count()
    assert ev == 3


def test_a_custom_status_a_person_chose_is_kept(client, db, ws_repo, make_issue, agent_user):
    client.post(_statuses(ws_repo), json={"label": "In review", "color": "teal"})
    issue = make_issue()
    client.patch(_iss(ws_repo, issue), json={"status": "in_review"})
    db.refresh(issue)
    # agent / workflow moves leave it where the person put it
    assert not issue_status.set_status(db, issue, "in_progress", actor=agent_user)
    assert not issue_status.set_status(db, issue, "dev_done")
    assert (issue.status, issue.status_source) == ("in_review", "person")
    # closing still closes; a forced move (e.g. sending back) still moves
    assert issue_status.set_status(db, issue, "in_progress", force=True)
    assert issue.status == "in_progress"


def test_a_predefined_status_a_person_chose_still_moves_with_the_work(client, db, ws_repo, make_issue,
                                                                     agent_user):
    issue = make_issue()
    client.patch(_iss(ws_repo, issue), json={"status": "in_progress"})
    db.refresh(issue)
    assert issue_status.set_status(db, issue, "dev_done", actor=agent_user, note="Handed off for review")
    assert (issue.status, issue.status_source) == ("dev_done", "agent")


def test_closed_issue_custom_status_is_not_protected(db, make_issue, owner):
    issue = make_issue(state=IssueState.CLOSED)
    issue.status, issue.status_source = "closed", "person"
    assert issue_status.set_status(db, issue, "open")


def test_new_issues_have_no_source(client, ws_repo, make_issue):
    issue = make_issue()
    assert client.get(_iss(ws_repo, issue)).json()["status_source"] is None


def test_history_keeps_status_keys_and_undo_puts_it_back_as_the_persons(client, db, ws_repo, make_issue,
                                                                       agent_user, owner):
    from app.services import agent_changes
    issue = make_issue()
    assert issue_status.set_status(db, issue, "blocked", actor=agent_user, note="Blocked: waiting on API")
    ev = (db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id, IssueEvent.event_type == "status_changed")
          .order_by(IssueEvent.created_at.desc()).first())
    assert (ev.payload["old_value"], ev.payload["new_value"]) == ("open", "blocked")
    agent_changes.undo(db, str(ev.id), owner)
    assert (issue.status, issue.status_source) == ("open", "person")
