"""Review and undo agent work (docs/agent-readiness-plan.md, M2): attribution on issue events, the
Agent changes feed, undo, and the "agent edits land as drafts" policy.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.issue_event import IssueEvent


@pytest.fixture(autouse=True)
def _agent_has_repo_access(monkeypatch):
    """The test agent isn't a workspace member; let it through repo-access checks (access control
    isn't what these tests are about)."""
    import app.api.agent as agent_api
    import app.api.issues as issues_api
    for mod in (agent_api, issues_api):
        if hasattr(mod, "ensure_repo_access"):
            monkeypatch.setattr(mod, "ensure_repo_access", lambda *a, **k: None)


@pytest.fixture()
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _issue_url(repo, issue):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{issue.number}"


def _feed(client, ws, **params):
    return client.get(f"/api/v1/workspaces/{ws.slug}/agent-changes", params=params)


def test_agent_issue_change_is_attributed_with_its_run(client, db, ws_repo, make_issue, agent_user):
    from app.models.agent_trace import AgentRun
    issue = make_issue()
    run = AgentRun(issue_id=issue.id, repository_id=ws_repo.id, agent_user_id=agent_user.id, status="running")
    db.add(run)
    db.flush()
    client.set_user(agent_user)
    assert client.patch(_issue_url(ws_repo, issue), json={"priority": "high"}).status_code == 200
    ev = db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id, IssueEvent.event_type == "priority_changed").one()
    assert ev.actor_type == "agent" and ev.run_id == run.id


def test_person_change_is_human_and_not_in_feed(client, db, ws_repo, support_ws, make_issue):
    issue = make_issue()
    client.patch(_issue_url(ws_repo, issue), json={"priority": "high"})
    ev = db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id, IssueEvent.event_type == "priority_changed").one()
    assert ev.actor_type == "human"
    assert all(i.get("issue_number") != issue.number for i in _feed(client, support_ws).json()["items"])


def test_feed_lists_agent_change_and_person_undoes_it(client, db, ws_repo, support_ws, make_issue, agent_user, owner):
    issue = make_issue()
    client.set_user(agent_user)
    client.patch(_issue_url(ws_repo, issue), json={"priority": "critical", "title": "Agent renamed"})

    client.set_user(owner)
    items = _feed(client, support_ws, kind="issue").json()["items"]
    mine = {i["event_type"]: i for i in items if i["issue_number"] == issue.number}
    assert mine["priority_changed"]["new_value"] == "critical" and mine["priority_changed"]["undoable"] is True
    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/agent-changes/{mine['title_changed']['id']}/undo")
    assert r.status_code == 200, r.text
    db.refresh(issue)
    assert issue.title != "Agent renamed" and issue.priority.value == "critical"   # only the title reverted
    again = client.post(f"/api/v1/workspaces/{support_ws.slug}/agent-changes/{mine['title_changed']['id']}/undo")
    assert again.status_code == 409
    revert = db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id, IssueEvent.event_type == "change_undone").one()
    assert str(revert.undo_of_id) == mine["title_changed"]["id"]


def test_undo_refuses_when_the_field_moved_on(client, db, ws_repo, support_ws, make_issue, agent_user, owner):
    issue = make_issue()
    client.set_user(agent_user)
    client.patch(_issue_url(ws_repo, issue), json={"priority": "critical"})
    client.set_user(owner)
    client.patch(_issue_url(ws_repo, issue), json={"priority": "low"})        # a person changed it since
    ev = (db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id, IssueEvent.event_type == "priority_changed",
                                      IssueEvent.actor_type == "agent").one())
    r = client.post(f"/api/v1/workspaces/{support_ws.slug}/agent-changes/{ev.id}/undo")
    assert r.status_code == 409
    db.refresh(issue)
    assert issue.priority.value == "low"


def test_agent_cannot_undo(client, db, ws_repo, support_ws, make_issue, agent_user, monkeypatch):
    from app.api import workspace_scoped
    monkeypatch.setattr(workspace_scoped, "get_user_roles", lambda *a, **k: ["agent"])
    issue = make_issue()
    client.set_user(agent_user)
    client.patch(_issue_url(ws_repo, issue), json={"priority": "critical"})
    ev = db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id, IssueEvent.event_type == "priority_changed").one()
    from app.services import agent_changes
    with pytest.raises(Exception) as e:
        agent_changes.undo(db, str(ev.id), agent_user)
    assert getattr(e.value, "status_code", None) == 403


def test_drafts_policy_stages_agent_edits_and_blocks_agent_publish(client, db, ws_repo, support_ws, make_spec_doc,
                                                                   agent_user, owner, monkeypatch):
    from app.core import doc_access
    monkeypatch.setattr(doc_access, "ensure_doc_write", lambda *a, **k: None)   # agent may write this doc
    r = client.put(f"/api/v1/workspaces/{support_ws.slug}/agent-changes/settings", json={"agent_edits_as_drafts": True})
    assert r.status_code == 200 and r.json()["agent_edits_as_drafts"] is True
    doc = make_spec_doc()
    live_before = doc.current_revision_id

    client.set_user(agent_user)
    base = f"/api/v1/repos/{ws_repo.owner.username}/{ws_repo.name}"
    rev = client.post(f"{base}/agent/documents/{doc.id}/revision", json={"content_text": "# Agent edit\nnew body"})
    assert rev.status_code == 201, rev.text
    assert rev.json()["draft"] is True
    db.refresh(doc)
    assert doc.current_revision_id == live_before and doc.draft_revision_id is not None
    assert client.post(f"{base}/documents/{doc.id}/publish").status_code == 403

    client.set_user(owner)
    pending = _feed(client, support_ws, kind="document").json()["pending_drafts"]
    assert any(p["document_id"] == str(doc.id) for p in pending)
    assert client.post(f"{base}/documents/{doc.id}/publish").status_code == 200


def test_only_owner_or_admin_changes_the_policy(client, support_ws, make_user, monkeypatch):
    from app.api import agent_changes as api, workspace_scoped
    member = make_user(user_type="human")
    monkeypatch.setattr(workspace_scoped, "get_user_roles", lambda *a, **k: ["user"])
    monkeypatch.setattr(api, "get_user_roles", lambda *a, **k: ["user"])
    client.set_user(member)
    r = client.put(f"/api/v1/workspaces/{support_ws.slug}/agent-changes/settings", json={"agent_edits_as_drafts": True})
    assert r.status_code == 403
