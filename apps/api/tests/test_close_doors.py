"""The previously-ungated close door (bead 0ni).

Door #1: an automation rule's ``change_issue_state`` action — must refuse to close a
spec-linked issue whose acceptance criteria are unmet (the AC-at-close gate), while
leaving non-spec issues freely closeable.

(Door #2 — the beads->Postgres sync-issues bridge — was removed in the Postgres
consolidation P3; the bridge and its tests no longer exist.)
"""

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
