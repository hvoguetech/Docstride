"""Agent-first P0.2 — agents work in drafts and move a spec through its stages.

An agent may draft, publish, discard, submit for review and reopen a bounced spec (all EXECUTE work);
approving stays human-only. Agent edits keep their gate: only while the spec is unapproved and
unlocked. Fenced visual blocks an agent writes are stored verbatim.

DB-backed; skips when the dev Postgres is unreachable (conftest)."""
from __future__ import annotations

import pytest

from app.models.document import ACStatus


@pytest.fixture(autouse=True)
def _repo_member_access(monkeypatch):
    # The client fixture stubs repo access in the API modules (the agent's live revision path);
    # the human draft/publish path resolves edit rights via core.doc_access, which checks the same
    # repo access — stub it identically so both paths see the agent as a repo member.
    monkeypatch.setattr("app.core.doc_access.ensure_repo_access", lambda *a, **k: None)


def _base(owner, repo, doc) -> str:
    return f"/api/v1/repos/{owner.username}/{repo.name}"


def _revise(client, owner, repo, doc, text, draft):
    return client.post(f"{_base(owner, repo, doc)}/agent/documents/{doc.id}/revision",
                       json={"content_text": text, "summary": "agent edit", "draft": draft})


def test_agent_draft_stays_off_live_until_published(client, owner, repo, agent_user, make_spec_doc, db):
    doc = make_spec_doc()
    live_before = doc.current_revision_id
    client.set_user(agent_user)

    r = _revise(client, owner, repo, doc, "# Spec\n\nDraft body", draft=True)
    assert r.status_code == 201, r.text
    assert r.json()["draft"] is True
    db.refresh(doc)
    assert doc.current_revision_id == live_before          # live untouched
    assert doc.draft_revision_id is not None

    p = client.post(f"{_base(owner, repo, doc)}/documents/{doc.id}/publish", json={"summary": "agent publish"})
    assert p.status_code == 200, p.text
    db.refresh(doc)
    assert doc.current_revision_id != live_before
    assert doc.draft_revision_id is None


def test_agent_can_discard_its_draft(client, owner, repo, agent_user, make_spec_doc, db):
    doc = make_spec_doc()
    client.set_user(agent_user)
    assert _revise(client, owner, repo, doc, "scratch", draft=True).status_code == 201
    d = client.delete(f"{_base(owner, repo, doc)}/documents/{doc.id}/draft")
    assert d.status_code == 204, d.text
    db.refresh(doc)
    assert doc.draft_revision_id is None


def test_agent_cannot_publish_once_spec_left_draft(client, owner, repo, agent_user, make_spec_doc, db):
    doc = make_spec_doc()
    client.set_user(agent_user)
    assert _revise(client, owner, repo, doc, "draft", draft=True).status_code == 201
    doc.readiness = "in_review"
    db.flush()
    p = client.post(f"{_base(owner, repo, doc)}/documents/{doc.id}/publish")
    assert p.status_code == 403, p.text


def test_agent_submits_for_review_but_cannot_approve(
    client, owner, repo, agent_user, make_spec_doc, make_section, make_ac, db
):
    doc = make_spec_doc()
    make_ac(make_section(doc), status=ACStatus.not_met)
    client.set_user(agent_user)

    s = client.post(f"{_base(owner, repo, doc)}/documents/{doc.id}/submit-for-review", json={})
    assert s.status_code == 200, s.text
    assert s.json()["readiness"] == "in_review"

    a = client.post(f"{_base(owner, repo, doc)}/documents/{doc.id}/approve", json={})
    assert a.status_code == 403, a.text   # approving stays human-only


def test_agent_reopens_a_bounced_spec(client, owner, repo, agent_user, make_spec_doc, db):
    doc = make_spec_doc(readiness="needs_rework")
    client.set_user(agent_user)
    r = client.post(f"{_base(owner, repo, doc)}/documents/{doc.id}/resume-editing")
    assert r.status_code == 200, r.text
    assert r.json()["readiness"] == "draft"


def test_agent_visual_blocks_are_stored_verbatim(client, owner, repo, agent_user, make_spec_doc, db):
    from app.models.document import DocumentRevision

    body = ("# Design\n\n```mermaid\nflowchart TD\n  A --> B\n```\n\n```datamodel\nmodel User {\n  id String @id\n}\n```\n\n"
            "```mockup\n<h1>Checkout</h1>\n```\n\n```excalidraw\n{\"elements\":[]}\n```\n")
    doc = make_spec_doc()
    client.set_user(agent_user)
    r = _revise(client, owner, repo, doc, body, draft=False)
    assert r.status_code == 201, r.text
    rev = db.query(DocumentRevision).filter(DocumentRevision.id == r.json()["id"]).first()
    assert rev.content_text == body   # the editor and read view load from content_text
