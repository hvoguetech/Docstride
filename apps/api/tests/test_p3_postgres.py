"""P3 (Postgres consolidation): close/dashboards/board/AC are Postgres-only.

Covers the P3 re-points:
  - GET /beads/status reports available:true from Postgres,
  - GET /beads/dashboard stats count issues by issues.status (epics=Milestones, releases=Release),
  - PATCH /beads/{id}?status=in_progress writes issues.status + a status_changed event,
  - report-blocker sets issues.status='blocked',
  - update-ac-status with a non-Postgres ac_id now 404s (the Dolt bead-metadata path is gone),
  - claiming a CLOSED issue reopens it (status->in_progress, reopened event).

Real-Postgres savepoint harness (conftest.py).
"""

from app.models.issue import IssueState
from app.services import activity_log


def _dashboard_url(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/dashboard"


def _status_url(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/status"


def _patch_bead_url(repo, bead_id):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/{bead_id}"


def _ac_url(repo, bead_id):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/update-ac-status?bead_id={bead_id}"


def _report_blocker_url(repo, issue_number):
    return (
        f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/report-blocker"
        f"?issue_number={issue_number}&reason=stuck"
    )


def _claim_url(repo, issue):
    return (
        f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/claim-issue"
        f"?issue_number={issue.number}"
    )


def test_beads_status_available(client, repo):
    resp = client.get(_status_url(repo))
    assert resp.status_code == 200, resp.text
    assert resp.json()["available"] is True


def test_dashboard_stats_from_postgres(client, db, repo, make_issue):
    from app.models.issue import Milestone
    from app.models.release import Release

    a = make_issue()  # open
    b = make_issue()
    c = make_issue()
    b.status = "in_progress"
    c.status = "closed"
    c.state = IssueState.CLOSED
    db.add(Milestone(repository_id=repo.id, title="Epic 1"))
    db.add(Release(repository_id=repo.id, name="v1.0"))
    db.flush()

    resp = client.get(_dashboard_url(repo))
    assert resp.status_code == 200, resp.text
    stats = resp.json()["stats"]
    assert stats["total"] == 3
    assert stats["open"] == 1
    assert stats["in_progress"] == 1
    assert stats["closed"] == 1
    assert stats["epics"] == 1
    assert stats["releases"] == 1


def test_patch_bead_in_progress_sets_status_and_event(client, db, repo, make_issue):
    issue = make_issue(external_ref="bd-ip")
    db.flush()
    resp = client.patch(_patch_bead_url(repo, "bd-ip"), params={"status": "in_progress"})
    assert resp.status_code == 200, resp.text
    db.refresh(issue)
    assert issue.status == "in_progress"
    rows = activity_log.get_activity(db, issue_id=issue.id)
    assert any(r["event_type"] == "status_changed" and r["new_value"] == "in_progress" for r in rows)


def test_report_blocker_sets_status_blocked(client, db, repo, make_issue):
    issue = make_issue(external_ref="bd-blk")
    db.flush()
    resp = client.post(_report_blocker_url(repo, issue.number))
    assert resp.status_code == 200, resp.text
    db.refresh(issue)
    assert issue.status == "blocked"


def test_update_ac_status_non_postgres_ac_404(client, db, repo, make_issue):
    """The Dolt bead-metadata AC fallback is gone: a non-Postgres ac_id now 404s."""
    make_issue(external_ref="bd-ac")
    db.flush()
    resp = client.post(
        _ac_url(repo, "bd-ac"),
        json={"ac_id": "not-a-uuid", "status": "met", "evidence": "proof"},
    )
    assert resp.status_code == 404, resp.text


def test_blocked_issue_excluded_from_ready_queue(client, db, repo, make_issue):
    """report_blocker sets status='blocked' (state stays OPEN); the ready-queue must
    exclude it so the dashboard 'blocked' count and the queue agree."""
    from app.services import issue_graph

    blocked = make_issue()
    blocked.status = "blocked"
    visible = make_issue()
    db.flush()
    ready_nums = [i.number for i in issue_graph.get_ready_issues(db, repo.id)]
    assert visible.number in ready_nums
    assert blocked.number not in ready_nums


def test_closing_bead_via_route_unblocks_dependent(client, db, repo, make_issue):
    """End-to-end: a dependent is hidden until its blocker is closed via the close ROUTE
    (the close write now sets state=CLOSED on Postgres, which the ready-query honours)."""
    from app.services import issue_graph

    blocker = make_issue(external_ref="bd-blocker")  # non-spec -> close passes the gate
    dependent = make_issue()
    issue_graph.add_dependency(db, dependent.id, blocker.id)
    db.flush()
    assert dependent.number not in [i.number for i in issue_graph.get_ready_issues(db, repo.id)]

    resp = client.post(
        f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/bd-blocker/close",
        params={"reason": "done"},
    )
    assert resp.status_code == 200, resp.text
    assert dependent.number in [i.number for i in issue_graph.get_ready_issues(db, repo.id)]


def test_dashboard_specs_and_releases_contents(client, db, repo, make_spec_doc, make_section):
    from app.models.release import Release, ReleaseState

    doc = make_spec_doc(readiness="agent_ready")
    make_section(doc)  # only docs with sections appear in the specs panel
    db.add(Release(repository_id=repo.id, name="v2.0", state=ReleaseState.open if hasattr(ReleaseState, "open") else list(ReleaseState)[0]))
    db.flush()

    body = client.get(_dashboard_url(repo)).json()
    spec_ids = {s["id"] for s in body["specs"]}
    assert str(doc.id) in spec_ids
    assert any(r["title"] == "v2.0" for r in body["releases"])


def test_patch_bead_non_close_unmirrored_404(client, repo):
    """A non-close PATCH to a bead with no Postgres mirror 404s (distinct from the close
    door, where a missing mirror is a 200 no-op)."""
    resp = client.patch(_patch_bead_url(repo, "bd-ghost"), params={"status": "in_progress"})
    assert resp.status_code == 404, resp.text


def test_report_blocker_spec_linked_reroutes_and_blocks(
    client, db, repo, make_issue, make_spec_doc, link_issue_doc
):
    issue = make_issue(external_ref="bd-blk-spec")
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    link_issue_doc(issue, doc)
    db.flush()

    resp = client.post(_report_blocker_url(repo, issue.number))
    assert resp.status_code == 200, resp.text
    assert resp.json()["specs_rerouted"]  # the reroute branch ran
    db.refresh(issue)
    assert issue.status == "blocked"


def test_update_ac_status_uuid_no_row_404(client, db, repo, make_issue):
    """A well-formed but absent AC UUID runs the Postgres query, finds no row, and 404s
    (the deleted Dolt Path-2 fallback no longer rescues it)."""
    import uuid

    make_issue(external_ref="bd-ac2")
    db.flush()
    resp = client.post(
        _ac_url(repo, "bd-ac2"),
        json={"ac_id": str(uuid.uuid4()), "status": "met", "evidence": "proof"},
    )
    assert resp.status_code == 404, resp.text


def test_claim_closed_issue_reopens(client, db, repo, agent_user, make_issue):
    """Claiming a CLOSED non-spec issue reopens it: state->open, status->in_progress,
    and a status_changed(closed->open) reopen event is recorded."""
    client.set_user(agent_user)
    issue = make_issue(state=IssueState.CLOSED)
    db.flush()

    resp = client.post(_claim_url(repo, issue), json={"agent_name": "claude"})
    assert resp.status_code == 200, resp.text

    db.refresh(issue)
    assert issue.state == IssueState.OPEN
    assert issue.status == "in_progress"
    rows = activity_log.get_activity(db, issue_id=issue.id)
    assert any(
        r["event_type"] == "status_changed" and r["old_value"] == "closed" and r["new_value"] == "open"
        for r in rows
    )
