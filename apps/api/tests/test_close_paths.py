"""The real close doors must enforce the AC-at-close gate (F16).

Three doors close work in the Dolt store + REST:
  1. REST:  PATCH /repos/{owner}/{repo}/issues/{number} with state=closed
  2. Dolt:  POST  /repos/{owner}/{repo}/beads/{bead_id}/close
  3. Dolt:  PATCH /repos/{owner}/{repo}/beads/{bead_id} with status=closed

All must refuse to close a spec-linked issue while any acceptance criterion is
unmet, and the REST door must advance linked specs to readiness 'done' on a
successful close. Door 3 (the bead PATCH-status route) used to be ungated — it is
covered here so it can never silently bypass the AC-at-close invariant again.
"""

from app.models.document import ACStatus


def _patch_url(repo, issue):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{issue.number}"


def _close_bead_url(repo, bead_id):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/{bead_id}/close"


def _patch_bead_url(repo, bead_id):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/{bead_id}"


# ── REST close (update_issue) ────────────────────────────────────────────────


def test_update_issue_close_blocked_on_unmet_ac(
    client, repo, make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    issue = make_issue()
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    make_ac(section, status=ACStatus.not_met)

    resp = client.patch(_patch_url(repo, issue), json={"state": "closed"})

    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert detail["message"] == "Transition blocked by gate rules"
    assert any(b["condition"] == "all_acceptance_criteria_met" for b in detail["blockers"])
    # The 409 (not 200) is the enforcement: the handler rolls the whole PATCH back
    # on a blocked transition, so the state was never persisted as 'closed'. Reading
    # the row back here is unreliable because that same db.rollback() also unwinds
    # the test's SAVEPOINT — the response status is the authoritative signal.


def test_update_issue_close_allowed_advances_readiness_to_done(
    client, repo, make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    issue = make_issue()
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    make_ac(section, status=ACStatus.met, evidence="https://ci.example/run/42")

    resp = client.patch(_patch_url(repo, issue), json={"state": "closed"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "closed"

    db.refresh(issue)
    db.refresh(doc)
    assert issue.state.value == "closed"
    # F16: 'done' is now reachable on a successful close.
    assert doc.readiness == "done"


def test_update_issue_close_done_reachable_from_agent_ready(
    client, repo, make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    """A close that skipped the claim step (spec still agent_ready) is normalised
    through in_progress so it still lands on 'done'."""
    issue = make_issue()
    doc = make_spec_doc(readiness="agent_ready", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    make_ac(section, status=ACStatus.met, evidence="proof")

    resp = client.patch(_patch_url(repo, issue), json={"state": "closed"})

    assert resp.status_code == 200, resp.text
    db.refresh(doc)
    assert doc.readiness == "done"


# ── Dolt close (close_bead) ──────────────────────────────────────────────────


def test_close_bead_blocked_on_unmet_ac(
    client, repo, make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    """The Postgres-mirrored bead carries external_ref == bead id. The bead close
    path resolves that mirror and runs the SAME checker, returning 409 (before any
    Dolt write) when an AC is unmet."""
    bead_id = "bd-test-1"
    issue = make_issue(external_ref=bead_id)
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    make_ac(section, status=ACStatus.not_met)

    resp = client.post(_close_bead_url(repo, bead_id), params={"reason": "done"})

    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert detail["bead_id"] == bead_id
    assert any(b["condition"] == "all_acceptance_criteria_met" for b in detail["blockers"])


# ── Dolt close via PATCH status (update_bead) ────────────────────────────────


def test_patch_bead_status_closed_blocked_on_unmet_ac(
    client, repo, make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    """The previously-ungated third close door: PATCH /beads/{id}?status=closed must
    run the SAME AC-at-close gate as the close route and return 409 (before any Dolt
    write) when an AC is unmet — a client cannot pick PATCH to dodge the gate."""
    bead_id = "bd-test-patch-blocked"
    issue = make_issue(external_ref=bead_id)
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    make_ac(section, status=ACStatus.not_met)

    resp = client.patch(_patch_bead_url(repo, bead_id), params={"status": "closed"})

    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert detail["bead_id"] == bead_id
    assert any(b["condition"] == "all_acceptance_criteria_met" for b in detail["blockers"])


def test_patch_bead_status_rejects_unknown_status(client, repo):
    """An arbitrary free-text status is rejected (400) before any Dolt write, so the
    close path is reachable only via the validated 'closed' value."""
    resp = client.patch(
        _patch_bead_url(repo, "bd-test-bogus"), params={"status": "totally-closed"}
    )
    assert resp.status_code == 400, resp.text
    assert "Invalid status" in resp.json()["detail"]
