"""The documents listing carries each spec's progress for the PRD dashboard.

readiness, open comment threads, who proposed the waiting revision, issues linked (and closed),
and acceptance criteria (met or waived counts as met).
"""
from __future__ import annotations

import pytest

from app.models.document import ACStatus, DocumentRevision
from app.models.issue import IssueState


@pytest.fixture(autouse=True)
def _repo_member_access(monkeypatch):
    monkeypatch.setattr("app.core.doc_access.ensure_repo_access", lambda *a, **k: None)


@pytest.fixture
def ws_repo(db, repo, support_ws):
    repo.workspace_id = support_ws.id
    db.flush()
    return repo


def _row(client, ws, doc):
    rows = client.get(f"/api/v1/workspaces/{ws.slug}/documents/listing").json()["documents"]
    return next(r for r in rows if r["id"] == str(doc.id))


def test_listing_reports_spec_progress(client, db, support_ws, ws_repo, owner, make_user, make_spec_doc,
                                       make_issue, link_issue_doc, make_section, make_ac):
    doc = make_spec_doc(readiness="in_progress")
    doc.workspace_id = support_ws.id
    agent = make_user(user_type="agent", username="prd-agent")
    draft = DocumentRevision(document_id=doc.id, revision_number=2, editor_id=agent.id, title=doc.title,
                             content_json={"type": "doc", "content": []}, content_html="", content_text="v2")
    db.add(draft); db.flush()
    doc.draft_revision_id = draft.id
    db.flush()

    link_issue_doc(make_issue(), doc)
    link_issue_doc(make_issue(state=IssueState.CLOSED), doc)
    link_issue_doc(make_issue(state=IssueState.CLOSED), doc)
    sec = make_section(doc)
    make_ac(sec, status=ACStatus.met)
    make_ac(sec, status=ACStatus.waived)
    make_ac(sec)

    row = _row(client, support_ws, doc)
    assert row["readiness"] == "in_progress"
    assert row["draft_by"] == "prd-agent"
    assert (row["issues_total"], row["issues_closed"]) == (3, 2)
    assert (row["acs_total"], row["acs_met"]) == (3, 2)
    assert row["open_threads"] == 0
    assert row["waiting_on_me"] is False


def test_listing_defaults_for_a_bare_spec(client, db, support_ws, ws_repo, make_spec_doc):
    doc = make_spec_doc()
    doc.workspace_id = support_ws.id
    db.flush()
    row = _row(client, support_ws, doc)
    assert row["readiness"] == "draft" and row["draft_by"] is None
    assert (row["issues_total"], row["acs_total"]) == (0, 0)
