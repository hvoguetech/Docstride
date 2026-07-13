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


# ── P3: the close write is now Postgres — the success path is reachable ───────


def test_close_bead_success(
    client, repo, make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    """A spec-linked bead whose ACs are met closes end-to-end on Postgres: state +
    status + closed_at set, readiness advanced to 'done', linked section implemented,
    and a 'closed' issue_event recorded. (Success path commits, so read-back is safe.)"""
    from app.services import activity_log

    bead_id = "bd-close-ok"
    issue = make_issue(external_ref=bead_id)
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    section.linked_issue_id = issue.id  # so the close path's section sync finds it
    make_ac(section, status=ACStatus.met, evidence="https://ci.example/run/42")
    db.flush()

    resp = client.post(_close_bead_url(repo, bead_id), params={"reason": "shipped"})
    assert resp.status_code == 200, resp.text

    db.refresh(issue)
    db.refresh(doc)
    db.refresh(section)
    assert issue.state.value == "closed"
    assert issue.status == "closed"
    assert issue.closed_at is not None
    assert doc.readiness == "done"
    assert section.status == "implemented"
    closed = next(
        (r for r in activity_log.get_activity(db, issue_id=issue.id) if r["event_type"] == "closed"),
        None,
    )
    assert closed is not None
    assert closed["comment"] == "shipped"


def test_patch_bead_status_closed_success(
    client, repo, make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, db
):
    """The PATCH close door behaves identically to the close route on Postgres."""
    bead_id = "bd-patch-ok"
    issue = make_issue(external_ref=bead_id)
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    link_issue_doc(issue, doc)
    section = make_section(doc)
    make_ac(section, status=ACStatus.waived)  # waived needs no evidence
    db.flush()

    resp = client.patch(
        _patch_bead_url(repo, bead_id), params={"status": "closed", "reason": "done via patch"}
    )
    assert resp.status_code == 200, resp.text
    db.refresh(issue)
    assert issue.state.value == "closed"
    assert issue.status == "closed"


def test_close_unknown_ref_404(client, repo, db):
    """A ref that resolves to no issue must 404 — NOT report a phantom close (atlas
    #145). Dolt is gone (P3), so an unresolved ref is genuinely unknown, not a
    mirror-less Dolt bead. The old behaviour returned 200 {"status":"closed"} here,
    which let agents mis-report work as done while the issue stayed open + locked."""
    resp = client.post(_close_bead_url(repo, "bd-no-mirror"), params={"reason": "x"})
    assert resp.status_code == 404, resp.text


def test_close_bead_by_number_closes_postgres_native_issue(client, repo, make_issue, db):
    """Regression for atlas #145: a Postgres-native issue (external_ref NULL, created
    via create_task) closed by its NUMBER through the bead close door actually closes.
    The old external_ref-only lookup missed it and returned a phantom 'closed'."""
    issue = make_issue()  # no external_ref, no linked spec
    assert issue.external_ref is None

    resp = client.post(_close_bead_url(repo, str(issue.number)), params={"reason": "done"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "closed"

    db.refresh(issue)
    assert issue.state.value == "closed"
    assert issue.status == "closed"
    assert issue.closed_at is not None
