"""P4 (Postgres consolidation): spec-staleness + churn re-homed on DocumentRevision.

  - run_lifecycle.bind_bead captures the linked spec's current_revision_id on the run
    (AgentRun.spec_revision_id) and no longer populates dolt_snapshot,
  - spec_tx.check_stale_pg(db, issue) reports stale iff the captured revision's Document
    has advanced to a newer current_revision_id,
  - GET /rework/{n}/spec-churn diffs the two runs' captured revisions' content_text.

Real-Postgres savepoint harness (conftest.py).
"""

from sqlalchemy import func

from app.models.document import ACStatus, DocumentRevision
from app.services import run_lifecycle
from app.services.spec_transactions import spec_tx


def _advance_doc(db, doc, owner, *, content_text: str) -> DocumentRevision:
    """Add a new revision to `doc` and make it current (next revision_number, so a second
    advance doesn't collide on uq_document_revision_number)."""
    next_n = (
        db.query(func.max(DocumentRevision.revision_number))
        .filter_by(document_id=doc.id)
        .scalar()
        or 0
    ) + 1
    rev = DocumentRevision(
        document_id=doc.id,
        revision_number=next_n,
        editor_id=owner.id,
        title=doc.title,
        content_json={"type": "doc", "content": []},
        content_html=f"<p>{content_text}</p>",
        content_text=content_text,
    )
    db.add(rev)
    db.flush()
    doc.current_revision_id = rev.id
    db.flush()
    return rev


def test_bind_bead_captures_spec_revision_not_dolt(
    db, repo, make_issue, make_spec_doc, link_issue_doc, agent_user
):
    issue = make_issue()
    doc = make_spec_doc()
    link_issue_doc(issue, doc)
    db.flush()

    run = run_lifecycle.open_run(db, session_id="p4-s1", agent_user_id=agent_user.id)
    run_lifecycle.bind_bead(db, run, issue=issue)
    db.flush()

    assert run.spec_revision_id == doc.current_revision_id
    assert run.dolt_snapshot is None  # no longer populated


def test_check_stale_pg_false_when_unchanged_true_when_advanced(
    db, repo, owner, make_issue, make_spec_doc, link_issue_doc, agent_user
):
    issue = make_issue()
    doc = make_spec_doc()
    link_issue_doc(issue, doc)
    run = run_lifecycle.open_run(db, session_id="p4-s2", agent_user_id=agent_user.id)
    run_lifecycle.bind_bead(db, run, issue=issue)  # captures the current revision
    db.flush()

    assert spec_tx.check_stale_pg(db, issue)["stale"] is False

    _advance_doc(db, doc, owner, content_text="the spec moved")
    res = spec_tx.check_stale_pg(db, issue)
    assert res["stale"] is True
    assert res["current_revision_id"] != res["snapshot_revision_id"]


def test_check_stale_pg_false_without_captured_revision(db, repo, make_issue):
    """No run captured a revision for this issue -> fail-open (not stale)."""
    issue = make_issue()
    db.flush()
    assert spec_tx.check_stale_pg(db, issue)["stale"] is False


def test_spec_churn_diffs_captured_revisions(
    client, db, repo, owner, make_issue, make_spec_doc, link_issue_doc, agent_user
):
    issue = make_issue(external_ref="bd-churn")
    doc = make_spec_doc()
    link_issue_doc(issue, doc)

    run1 = run_lifecycle.open_run(db, session_id="p4-r1", agent_user_id=agent_user.id)
    run_lifecycle.bind_bead(db, run1, issue=issue)  # captures rev1
    db.flush()
    _advance_doc(db, doc, owner, content_text="brand new spec body")
    run2 = run_lifecycle.open_run(db, session_id="p4-r2", agent_user_id=agent_user.id)
    run_lifecycle.bind_bead(db, run2, issue=issue)  # captures rev2
    db.flush()

    url = (
        f"/api/v1/repos/{repo.owner.username}/{repo.name}/rework/{issue.number}"
        f"/spec-churn?from_run={run1.id}&to_run={run2.id}"
    )
    resp = client.get(url)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available"] is True
    assert body["from_revision"] != body["to_revision"]
    assert body["changes"] and body["changes"][0]["field"] == "content_text"
    assert "brand new spec body" in body["changes"][0]["diff"]


def test_spec_churn_unavailable_without_revision(
    client, db, repo, make_issue, agent_user
):
    """A run that bound an issue with no linked spec captured no revision -> available:false."""
    issue = make_issue(external_ref="bd-norev")
    run1 = run_lifecycle.open_run(db, session_id="p4-n1", agent_user_id=agent_user.id)
    run_lifecycle.bind_bead(db, run1, issue=issue)  # no linked doc -> spec_revision_id None
    run2 = run_lifecycle.open_run(db, session_id="p4-n2", agent_user_id=agent_user.id)
    run_lifecycle.bind_bead(db, run2, issue=issue)
    db.flush()

    url = (
        f"/api/v1/repos/{repo.owner.username}/{repo.name}/rework/{issue.number}"
        f"/spec-churn?from_run={run1.id}&to_run={run2.id}"
    )
    resp = client.get(url)
    assert resp.status_code == 200, resp.text
    assert resp.json()["available"] is False


def test_close_route_blocks_on_real_staleness(
    client, db, repo, owner, make_issue, make_spec_doc, link_issue_doc, make_section, make_ac, agent_user
):
    """End-to-end through the close ROUTE (no monkeypatch): claim captures the revision,
    the spec then advances, and the close is gated 409 spec_stale. ACs are met so the AC
    gate passes and we actually reach the staleness gate."""
    issue = make_issue(external_ref="bd-stale-e2e")
    doc = make_spec_doc(readiness="in_progress", is_locked=True)
    link_issue_doc(issue, doc)
    make_ac(make_section(doc), status=ACStatus.met, evidence="proof")

    run = run_lifecycle.open_run(db, session_id="stale-e2e", agent_user_id=agent_user.id)
    run_lifecycle.bind_bead(db, run, issue=issue)  # captures the current revision
    db.flush()
    _advance_doc(db, doc, owner, content_text="the spec moved under the agent")

    resp = client.post(
        f"/api/v1/repos/{repo.owner.username}/{repo.name}/beads/bd-stale-e2e/close",
        params={"reason": "done"},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["reason"] == "spec_stale"


def test_staleness_uses_locker_run_not_global_latest(
    db, repo, owner, make_issue, make_spec_doc, link_issue_doc, make_user
):
    """The F16 fix: staleness is evaluated against the agent currently holding the claim,
    so a re-claim by a different agent can't mask a real staleness for the original one."""
    issue = make_issue()
    doc = make_spec_doc()
    link_issue_doc(issue, doc)
    agent1 = make_user(user_type="agent")
    agent2 = make_user(user_type="agent")

    run1 = run_lifecycle.open_run(db, session_id="lk-s1", agent_user_id=agent1.id)
    run_lifecycle.bind_bead(db, run1, issue=issue)  # captures rev1
    db.flush()
    _advance_doc(db, doc, owner, content_text="rev2 body")
    run2 = run_lifecycle.open_run(db, session_id="lk-s2", agent_user_id=agent2.id)
    run_lifecycle.bind_bead(db, run2, issue=issue)  # captures rev2
    db.flush()

    # agent2 (re-claimed at rev2) holds the lock -> not stale (working from current).
    issue.locked_by_id = agent2.id
    db.flush()
    assert spec_tx.check_stale_pg(db, issue)["stale"] is False

    # agent1 (still on rev1) holds the lock -> stale, even though a later run captured rev2.
    issue.locked_by_id = agent1.id
    db.flush()
    assert spec_tx.check_stale_pg(db, issue)["stale"] is True


def test_check_stale_endpoint_flips_after_advance(
    client, db, repo, owner, make_issue, make_spec_doc, link_issue_doc, agent_user
):
    issue = make_issue(external_ref="bd-cs")
    doc = make_spec_doc()
    link_issue_doc(issue, doc)
    run = run_lifecycle.open_run(db, session_id="cs1", agent_user_id=agent_user.id)
    run_lifecycle.bind_bead(db, run, issue=issue)
    db.flush()

    url = f"/api/v1/repos/{repo.owner.username}/{repo.name}/agent/check-stale?bead_id=bd-cs"
    assert client.get(url).json()["stale"] is False
    _advance_doc(db, doc, owner, content_text="moved")
    assert client.get(url).json()["stale"] is True
