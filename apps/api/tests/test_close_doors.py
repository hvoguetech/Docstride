"""The two previously-ungated close doors (bead 0ni).

Door #1: an automation rule's ``change_issue_state`` action.
Door #2: the beads->Postgres sync mirroring a bead closed directly in Dolt.

Both must now refuse to close a spec-linked issue whose acceptance criteria are
unmet — the same AC-at-close gate the REST/bead close paths enforce — while leaving
non-spec issues freely closeable.
"""

import app.api.beads_api as beads_api
from app.services.automation_engine import engine
from app.models.issue import IssueState
from app.models.document import ACStatus


# ── Door #1: automation engine change_issue_state ────────────────────────────


def _change_state(db, issue, state="closed"):
    return engine._action_change_issue_state(
        {"state": state}, {"issue": {"id": str(issue.id)}}, db
    )


def test_automation_close_blocked_when_ac_unmet(
    db, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc
):
    issue = make_issue()
    doc = make_spec_doc()
    link_issue_doc(issue, doc)
    make_ac(make_section(doc), status=ACStatus.not_met)

    res = _change_state(db, issue)

    assert res["status"] == "blocked"
    assert res["blockers"]
    db.refresh(issue)
    assert issue.state == IssueState.OPEN


def test_automation_close_allowed_when_ac_satisfied(
    db, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc
):
    issue = make_issue()
    doc = make_spec_doc()
    link_issue_doc(issue, doc)
    make_ac(make_section(doc), status=ACStatus.waived)  # waived needs no evidence

    res = _change_state(db, issue)

    assert res["status"] == "success"
    db.refresh(issue)
    assert issue.state == IssueState.CLOSED


def test_automation_non_spec_issue_closes_freely(db, make_issue):
    issue = make_issue()  # no linked spec -> gate is a no-op
    res = _change_state(db, issue)
    assert res["status"] == "success"
    db.refresh(issue)
    assert issue.state == IssueState.CLOSED


# ── Door #2: beads -> Postgres sync (mirrors a Dolt `bd close`) ───────────────


def _sync_url(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/sync-issues"


def _fake_closed_bead(bead_id):
    return [{"id": bead_id, "issue_type": "task", "status": "closed", "priority": 2, "title": "T"}]


def test_sync_does_not_force_close_spec_linked_issue(
    client, db, repo, make_issue, make_spec_doc, make_section, make_ac, link_issue_doc, monkeypatch
):
    issue = make_issue(external_ref="bd-x1")
    doc = make_spec_doc()
    link_issue_doc(issue, doc)
    make_ac(make_section(doc), status=ACStatus.not_met)

    monkeypatch.setattr(beads_api.beads_service, "list_all", lambda: _fake_closed_bead("bd-x1"))

    resp = client.post(_sync_url(repo))
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert any(bc["bead_id"] == "bd-x1" for bc in data["blocked_closes"])
    db.refresh(issue)
    assert issue.state == IssueState.OPEN  # the Dolt close did not force it shut


def test_sync_closes_non_spec_issue(client, db, repo, make_issue, monkeypatch):
    issue = make_issue(external_ref="bd-x2")  # no linked spec

    monkeypatch.setattr(beads_api.beads_service, "list_all", lambda: _fake_closed_bead("bd-x2"))

    resp = client.post(_sync_url(repo))
    assert resp.status_code == 200, resp.text
    assert resp.json()["blocked_closes"] == []
    db.refresh(issue)
    assert issue.state == IssueState.CLOSED
