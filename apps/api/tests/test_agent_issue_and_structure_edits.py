"""Agent-first P0.3 (API side): issue type is settable and audited; agents can edit spec
structure (sections, acceptance-criteria wording) under the usual gate; agents can't retire a
document by superseding it through create; agent reads (comments, gate preview, members) work.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.issue_event import IssueEvent


@pytest.fixture(autouse=True)
def _repo_member_access(monkeypatch):
    # Same stub as the client fixture's API-module patch, for core.doc_access / repositories.
    monkeypatch.setattr("app.core.doc_access.ensure_repo_access", lambda *a, **k: None)
    monkeypatch.setattr("app.api.repositories.ensure_repo_access", lambda *a, **k: None)


def _r(owner, repo) -> str:
    return f"/api/v1/repos/{owner.username}/{repo.name}"


# ── issue type ──────────────────────────────────────────────────────────────────

def test_issue_type_on_create_and_update_is_audited(client, owner, repo, db):
    r = client.post(f"{_r(owner, repo)}/issues", json={"title": "Typed", "type": "bug"})
    assert r.status_code == 201, r.text
    number = r.json()["number"]
    from app.models.issue import Issue
    issue = db.query(Issue).filter(Issue.repository_id == repo.id, Issue.number == number).first()
    assert issue.type == "bug"

    u = client.patch(f"{_r(owner, repo)}/issues/{number}", json={"type": "feature"})
    assert u.status_code == 200, u.text
    db.refresh(issue)
    assert issue.type == "feature"
    ev = db.query(IssueEvent).filter(IssueEvent.issue_id == issue.id, IssueEvent.event_type == "type_changed").first()
    assert ev is not None and ev.payload == {"old_value": "bug", "new_value": "feature"}


def test_issue_type_defaults_and_validates(client, owner, repo, db):
    r = client.post(f"{_r(owner, repo)}/issues", json={"title": "Untyped"})
    assert r.status_code == 201, r.text
    from app.models.issue import Issue
    issue = db.query(Issue).filter(Issue.repository_id == repo.id, Issue.number == r.json()["number"]).first()
    assert issue.type == "task"
    bad = client.patch(f"{_r(owner, repo)}/issues/{issue.number}", json={"type": "story"})
    assert bad.status_code == 422


# ── spec structure edits by agents ───────────────────────────────────────────────

def test_agent_edits_section_and_ac_while_draft(client, owner, repo, agent_user, make_spec_doc, make_section, make_ac, db):
    doc = make_spec_doc()
    sec = make_section(doc)
    ac = make_ac(sec)
    client.set_user(agent_user)
    base = f"{_r(owner, repo)}/documents/{doc.id}/sections/{sec.id}"

    assert client.patch(base, json={"title": "Renamed by agent"}).status_code == 200
    a = client.patch(f"{base}/acceptance-criteria/{ac.id}", json={"description": "Clearer wording"})
    assert a.status_code == 200, a.text
    assert a.json()["description"] == "Clearer wording"
    assert client.delete(base).status_code == 200


def test_agent_structure_edits_refused_once_approved_but_status_allowed(
    client, owner, repo, agent_user, make_spec_doc, make_section, db
):
    doc = make_spec_doc(readiness="agent_ready")
    sec = make_section(doc)
    client.set_user(agent_user)
    base = f"{_r(owner, repo)}/documents/{doc.id}/sections/{sec.id}"
    assert client.patch(base, json={"title": "No"}).status_code == 403
    assert client.delete(base).status_code == 403
    # Progress tracking on an approved spec is still allowed.
    assert client.patch(base, json={"status": "in_progress"}).status_code == 200


def test_agent_cannot_supersede_via_create(client, owner, repo, agent_user, make_spec_doc, db):
    old = make_spec_doc()
    client.set_user(agent_user)
    r = client.post(f"{_r(owner, repo)}/documents", json={"title": "v2", "supersedes_id": str(old.id)})
    assert r.status_code == 403, r.text


# ── agent reads ──────────────────────────────────────────────────────────────────

def test_agent_reads_comments_gate_preview_and_members(client, owner, repo, agent_user, make_issue, db):
    issue = make_issue()
    assert client.post(f"{_r(owner, repo)}/issues/{issue.number}/comments", json={"body": "hi"}).status_code == 201
    client.set_user(agent_user)
    c = client.get(f"{_r(owner, repo)}/issues/{issue.number}/comments")
    assert c.status_code == 200 and c.json()[0]["body"] == "hi"
    g = client.post(f"{_r(owner, repo)}/issues/{issue.number}/check-transition", json={"to_state": "closed"})
    assert g.status_code == 200 and "allowed" in g.json()
    m = client.get(f"{_r(owner, repo)}/members")
    assert m.status_code == 200 and any(u["username"] == owner.username for u in m.json())
