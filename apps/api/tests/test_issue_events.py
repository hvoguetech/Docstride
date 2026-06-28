"""P2 (Postgres consolidation): the activity log on Postgres (issue_events).

Covers the reachable P2 surface:
  - activity_log.record_event / get_activity (service): issue-scoped, repo-scoped,
    payload round-trip, bead_ref-only (no Postgres issue),
  - decompose emits a 'created' event per child,
  - GET /beads/activity reads issue_events (repo-wide and issue-scoped),
  - GET /beads/dashboard recent_activity is sourced from issue_events,
  - GET /agent/work-tree rebuilds the tree from 'parent' edges with issue_events activity,
  - reroute (report-blocker) emits a 'blocker_reported' event,
  - run_lifecycle bind_bead/close_run emit run_started/run_completed.

NOTE: the close-path and update_bead 'status'/'assigned' events are wired but sit behind
the dead-Dolt write that 500s today; they activate in P3 when that write moves to Postgres.

Real-Postgres savepoint harness (conftest.py).
"""

import uuid

from app.models.issue import IssueState
from app.models.issue_event import IssueEvent
from app.services import activity_log
from app.services import run_lifecycle
from app.api.agent import reroute_specs_to_rework


def _activity_url(repo, bead_id=None):
    base = f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/activity"
    return f"{base}?bead_id={bead_id}" if bead_id else base


def _decompose_url(repo, bead_id):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/{bead_id}/decompose"


def _dashboard_url(repo):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/dashboard"


def _work_tree_url(repo, issue_number):
    return f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/work-tree?issue_number={issue_number}"


# ── service ──────────────────────────────────────────────────────────────────


def test_record_event_and_get_activity(db, repo, make_issue):
    issue = make_issue()
    activity_log.record_event(
        db, "status_changed", issue=issue, actor="alice",
        old_value="open", new_value="closed", comment="done",
    )
    db.flush()

    rows = activity_log.get_activity(db, issue_id=issue.id)
    assert len(rows) == 1
    ev = rows[0]
    assert ev["event_type"] == "status_changed"
    assert ev["actor"] == "alice"
    assert ev["old_value"] == "open"
    assert ev["new_value"] == "closed"
    assert ev["comment"] == "done"
    assert ev["issue_title"] == issue.title


def test_record_event_bead_ref_only(db, repo, make_issue):
    """An event for a bead with no Postgres mirror: issue_id null, bead ref preserved,
    still visible repo-wide when a repository_id is supplied."""
    activity_log.record_event(
        db, "created", bead_ref="bd-orphan", repository_id=repo.id, actor="platform",
    )
    db.flush()
    row = db.query(IssueEvent).filter_by(bead_external_ref="bd-orphan").one()
    assert row.issue_id is None
    assert row.repository_id == repo.id

    rows = activity_log.get_activity(db, repository_id=repo.id)
    assert any(r["bead_id"] == "bd-orphan" for r in rows)


def test_get_activity_newest_first_and_scoping(db, repo, make_issue):
    import datetime as dt

    a = make_issue()
    b = make_issue()
    e_created = activity_log.record_event(db, "created", issue=a, actor="x")
    activity_log.record_event(db, "created", issue=b, actor="x")
    e_closed = activity_log.record_event(db, "closed", issue=a, actor="x")
    # Events emitted in one transaction share created_at (transaction-start now()); set
    # explicit timestamps so the newest-first assertion is deterministic.
    e_created.created_at = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    e_closed.created_at = dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc)
    db.flush()

    a_rows = activity_log.get_activity(db, issue_id=a.id)
    assert [r["event_type"] for r in a_rows] == ["closed", "created"]  # newest first
    assert len(activity_log.get_activity(db, issue_id=b.id)) == 1
    assert len(activity_log.get_activity(db, repository_id=repo.id)) == 3


# ── endpoints ────────────────────────────────────────────────────────────────


def test_decompose_emits_created_events(client, db, repo, make_issue):
    make_issue(external_ref="bd-parent")
    db.flush()
    resp = client.post(
        _decompose_url(repo, "bd-parent"),
        json={"subtasks": [{"title": "one"}, {"title": "two"}]},
    )
    assert resp.status_code == 200, resp.text
    created = db.query(IssueEvent).filter_by(event_type="created").all()
    assert len(created) == 2
    assert all(e.issue_id is not None for e in created)


def test_body_changed_event_stores_old_and_new_text(client, db, repo, make_issue):
    """Editing an issue's description logs a body_changed event carrying the full
    before/after text (not just a 'description edited' marker)."""
    issue = make_issue()
    issue.body = "original description"
    db.flush()

    resp = client.patch(
        f"/api/v1/repos/{repo.owner.username}/{repo.name}/issues/{issue.number}",
        json={"body": "rewritten description"},
    )
    assert resp.status_code == 200, resp.text

    ev = db.query(IssueEvent).filter_by(
        issue_id=issue.id, event_type="body_changed").first()
    assert ev is not None
    assert ev.payload["old_value"] == "original description"
    assert ev.payload["new_value"] == "rewritten description"


def test_activity_endpoint_repo_and_issue_scoped(client, db, repo, make_issue):
    a = make_issue(external_ref="bd-a")
    b = make_issue(external_ref="bd-b")
    activity_log.record_event(db, "created", issue=a, actor="x")
    activity_log.record_event(db, "created", issue=b, actor="x")
    db.commit()

    repo_wide = client.get(_activity_url(repo))
    assert repo_wide.status_code == 200, repo_wide.text
    assert repo_wide.json()["source"] == "postgres"
    assert len(repo_wide.json()["entries"]) == 2

    just_a = client.get(_activity_url(repo, "bd-a"))
    assert just_a.status_code == 200, just_a.text
    entries = just_a.json()["entries"]
    assert len(entries) == 1
    assert entries[0]["issue_title"] == a.title


def test_dashboard_recent_activity_from_postgres(client, db, repo, make_issue):
    a = make_issue()
    activity_log.record_event(db, "closed", issue=a, actor="bob", comment="shipped")
    db.commit()
    resp = client.get(_dashboard_url(repo))
    assert resp.status_code == 200, resp.text
    recent = resp.json()["recent_activity"]
    assert any(e["event_type"] == "closed" and e["actor"] == "bob" for e in recent)


def test_work_tree_from_parent_edges_and_events(client, db, repo, make_issue):
    from app.models.issue import Issue

    make_issue(external_ref="bd-root")
    db.flush()
    # Decompose builds children + 'parent' edges + 'created' events.
    dec = client.post(
        _decompose_url(repo, "bd-root"),
        json={"subtasks": [{"title": "child-1"}, {"title": "child-2"}]},
    )
    assert dec.status_code == 200, dec.text

    # The work-tree is rooted at the parent issue (by number).
    parent = db.query(Issue).filter(Issue.external_ref == "bd-root").one()
    wt = client.get(_work_tree_url(repo, parent.number))
    assert wt.status_code == 200, wt.text
    body = wt.json()
    assert body["issue_number"] == parent.number
    assert len(body["tree"]) == 1
    root_node = body["tree"][0]
    # two children via 'parent' edges
    assert len(root_node["children"]) == 2
    titles = {c["title"] for c in root_node["children"]}
    assert titles == {"child-1", "child-2"}
    # each child has a 'created' activity event
    for child in root_node["children"]:
        assert any(e["event_type"] == "created" for e in child["activity"])


def test_reroute_emits_blocker_reported(db, repo, owner, make_issue, make_spec_doc, make_section, link_issue_doc):
    issue = make_issue()
    doc = make_spec_doc(readiness="in_progress")  # only in_progress -> needs_rework is valid
    link_issue_doc(issue, doc)

    rerouted = reroute_specs_to_rework(db, issue, "spec is wrong", owner)
    assert rerouted  # rerouted at least one doc
    db.flush()

    rows = activity_log.get_activity(db, issue_id=issue.id)
    assert any(r["event_type"] == "blocker_reported" for r in rows)
    ev = next(r for r in rows if r["event_type"] == "blocker_reported")
    assert ev["new_value"] == "needs_rework"


# ── run lifecycle ────────────────────────────────────────────────────────────


def test_run_lifecycle_emits_run_events(db, repo, make_issue, agent_user):
    issue = make_issue(external_ref="bd-run")
    run = run_lifecycle.open_run(
        db, session_id=f"sess-{uuid.uuid4().hex[:8]}",
        agent_user_id=agent_user.id, agent_name="agent-1",
    )
    run_lifecycle.bind_bead(db, run, issue=issue)
    db.flush()
    started = activity_log.get_activity(db, issue_id=issue.id)
    assert any(e["event_type"] == "run_started" for e in started)

    started_ev = next(e for e in started if e["event_type"] == "run_started")
    assert started_ev["actor"] == "agent-1"
    assert started_ev["comment"] == f"run {run.id}"

    run_lifecycle.close_run(db, run, status="completed")
    db.flush()
    rows = activity_log.get_activity(db, issue_id=issue.id)
    completed = next((e for e in rows if e["event_type"] == "run_completed"), None)
    assert completed is not None
    assert completed["actor"] == "agent-1"
    assert completed["comment"] == f"run {run.id} completed"


# ── coverage the adversarial review flagged as missing ───────────────────────


def test_get_activity_honors_limit(db, repo, make_issue):
    import datetime as dt

    issue = make_issue()
    base = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
    for i in range(5):
        ev = activity_log.record_event(db, "created", issue=issue, actor="x")
        ev.created_at = base + dt.timedelta(minutes=i)
    db.flush()
    rows = activity_log.get_activity(db, issue_id=issue.id, limit=2)
    assert len(rows) == 2
    # newest first — compare as datetimes (rows may render in different tz offsets).
    assert dt.datetime.fromisoformat(rows[0]["created_at"]) >= dt.datetime.fromisoformat(
        rows[1]["created_at"]
    )


def test_activity_endpoint_unresolvable_bead_id_falls_back_to_repo_wide(client, db, repo, make_issue):
    a = make_issue(external_ref="bd-a")
    activity_log.record_event(db, "created", issue=a, actor="x")
    db.commit()
    # bd-ghost resolves to no issue -> documented repo-wide fallback (not empty/404).
    resp = client.get(_activity_url(repo, "bd-ghost"))
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["entries"]) == 1


def test_record_event_orphan_not_visible_in_other_repo(db, repo, make_user):
    from app.models.repository import Repository, RepositoryVisibility

    activity_log.record_event(db, "created", bead_ref="bd-orphan", repository_id=repo.id, actor="p")
    owner2 = make_user()
    repo2 = Repository(
        owner_id=owner2.id,
        name=f"other_{uuid.uuid4().hex[:8]}",
        visibility=RepositoryVisibility.PRIVATE,
    )
    db.add(repo2)
    db.flush()
    assert not any(
        r["bead_id"] == "bd-orphan" for r in activity_log.get_activity(db, repository_id=repo2.id)
    )
    assert any(
        r["bead_id"] == "bd-orphan" for r in activity_log.get_activity(db, repository_id=repo.id)
    )


def test_work_tree_childless_single_node(client, db, repo, make_issue):
    from app.models.issue import Issue

    make_issue(external_ref="bd-solo")
    db.flush()
    solo = db.query(Issue).filter(Issue.external_ref == "bd-solo").one()
    wt = client.get(_work_tree_url(repo, solo.number))
    assert wt.status_code == 200, wt.text
    body = wt.json()
    assert len(body["tree"]) == 1
    assert body["tree"][0]["children"] == []
    assert body["total_beads"] == 1


def test_work_tree_nested_grandchild(client, db, repo, make_issue):
    from app.models.issue import Issue
    from app.services import issue_graph

    make_issue(external_ref="bd-gp")
    db.flush()
    gp = db.query(Issue).filter(Issue.external_ref == "bd-gp").one()
    parent = make_issue()
    grandchild = make_issue()
    issue_graph.add_dependency(db, parent.id, gp.id, type="parent")
    issue_graph.add_dependency(db, grandchild.id, parent.id, type="parent")
    db.flush()

    wt = client.get(_work_tree_url(repo, gp.number)).json()
    root = wt["tree"][0]
    assert len(root["children"]) == 1
    assert root["children"][0]["children"][0]["issue_number"] == grandchild.number
    assert wt["total_beads"] == 3


def test_work_tree_visited_dedup_diamond(client, db, repo, make_issue):
    """A 'parent'-edge diamond (w has two parents) must not hang or duplicate w — the
    shared visited set renders w once. ('parent' edges have no cycle guard.)"""
    from app.models.issue import Issue
    from app.services import issue_graph

    make_issue(external_ref="bd-top")
    db.flush()
    top = db.query(Issue).filter(Issue.external_ref == "bd-top").one()
    y = make_issue()
    z = make_issue()
    w = make_issue()
    issue_graph.add_dependency(db, y.id, top.id, type="parent")
    issue_graph.add_dependency(db, z.id, top.id, type="parent")
    issue_graph.add_dependency(db, w.id, y.id, type="parent")
    issue_graph.add_dependency(db, w.id, z.id, type="parent")  # second parent edge
    db.flush()

    wt = client.get(_work_tree_url(repo, top.number))
    assert wt.status_code == 200, wt.text
    # top, y, z, w — w counted once despite two parents.
    assert wt.json()["total_beads"] == 4
