"""Completion of the spec-review / agent-execution workflows (bead ap2).

Covers:
  * the blocker reversal is now reachable from BOTH the canonical /agent/report-blocker
    and the legacy /beads/report-blocker (no more silent dead-end stub);
  * staleness is ENFORCED in the shared close path (not advisory);
  * the document detail response surfaces REAL revisions (not mock).
"""

import pytest

from app.models.document import DocumentReview, ReviewStatus
from app.models.issue import IssueState


def _agent_blocker_url(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/report-blocker"


def _legacy_blocker_url(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/report-blocker"


# ── blocker reversal reachable from both entry points ─────────────────────────


def _assert_reverted(db, doc, issue):
    db.refresh(doc)
    assert doc.readiness == "needs_rework"
    assert doc.is_locked is False
    review = db.query(DocumentReview).filter(
        DocumentReview.document_id == doc.id,
        DocumentReview.issue_id == issue.id,
        DocumentReview.status == ReviewStatus.CHANGES_REQUESTED,
    ).first()
    assert review is not None


def test_agent_report_blocker_reverses_spec(client, db, repo, make_issue, make_spec_doc, link_issue_doc):
    issue = make_issue()
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    link_issue_doc(issue, doc)

    resp = client.post(
        _agent_blocker_url(repo),
        params={"issue_number": issue.number},
        json={"reason": "spec is ambiguous"},
    )
    assert resp.status_code == 200, resp.text
    assert str(doc.id) in resp.json()["specs_rerouted"]
    _assert_reverted(db, doc, issue)


def test_legacy_beads_report_blocker_now_reverses_spec(
    client, db, repo, make_issue, make_spec_doc, link_issue_doc, monkeypatch
):
    async def _noop(*a, **k):
        return None
    monkeypatch.setattr("app.services.notifications.notify_assignment", _noop)

    issue = make_issue(external_ref="bd-blk")
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    link_issue_doc(issue, doc)

    resp = client.post(_legacy_blocker_url(repo), params={"issue_number": issue.number, "reason": "bad spec"})
    assert resp.status_code == 200, resp.text
    assert str(doc.id) in resp.json()["specs_rerouted"]
    _assert_reverted(db, doc, issue)


def test_legacy_beads_report_blocker_lenient_for_non_spec(client, db, repo, monkeypatch):
    async def _noop(*a, **k):
        return None
    monkeypatch.setattr("app.services.notifications.notify_assignment", _noop)

    # No issue/spec to resolve -> stays lenient, no reroute, still 200.
    resp = client.post(_legacy_blocker_url(repo), params={"reason": "stuck"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["specs_rerouted"] == []


# ── staleness enforced in the close path ──────────────────────────────────────


def test_close_blocked_when_spec_stale(client, db, repo, make_issue, monkeypatch):
    from app.services.spec_transactions import spec_tx
    # P4: the close gate now calls the Postgres staleness check (db, issue).
    monkeypatch.setattr(
        spec_tx, "check_stale_pg",
        lambda db, issue: {"stale": True, "changes": [{"field": "document"}]},
    )

    issue = make_issue(external_ref="bd-stale")
    resp = client.post(
        f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/{issue.external_ref}/close",
        params={"reason": "done"},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["reason"] == "spec_stale"
    db.refresh(issue)
    assert issue.state == IssueState.OPEN


# ── real revision history surfaced ────────────────────────────────────────────


def test_document_detail_returns_real_revisions(client, db, repo, make_spec_doc):
    doc = make_spec_doc()  # the fixture creates revision #1
    resp = client.get(f"/api/v1/repos/{repo.owner.username}/{repo.name}/documents/{doc.id}")
    assert resp.status_code == 200, resp.text
    revisions = resp.json()["revisions"]
    assert len(revisions) >= 1
    assert revisions[0]["revision_number"] == 1
    # summaries carry no content payload
    assert "content_html" not in revisions[0]
