"""Run control-plane soft actions (7i5.6).

cancel_run aborts the run + frees the bead's claim-lock; requeue_run reopens/unblocks the
issue + frees the lock so it re-enters the ready-queue. These are SOFT (server-side state
only) — no remote agent is killed (that's the deferred control channel, bead 1y4). The
HTTP endpoints add owner/admin RBAC (same proven pattern as fleet.force_release_lock); here
we pin the state-transition core via the service functions.

Real-Postgres savepoint harness (conftest.py).
"""

import uuid
from datetime import datetime, timezone

from app.models.issue import IssueState
from app.services import run_control, run_lifecycle


def _run_on(db, agent_user, issue):
    run = run_lifecycle.open_run(
        db, session_id=f"s-{uuid.uuid4().hex[:8]}", agent_user_id=agent_user.id, agent_name="t"
    )
    run_lifecycle.bind_bead(db, run, issue=issue)
    return run


def test_cancel_aborts_run_and_frees_lock(db, agent_user, make_issue, owner):
    issue = make_issue()
    issue.is_locked = True
    issue.locked_by_id = owner.id
    issue.status = "in_progress"
    db.flush()
    run = _run_on(db, agent_user, issue)

    freed = run_control.cancel_run(db, run, actor="op", reason="stuck")

    assert run.status == "aborted"
    assert freed is not None and freed.id == issue.id
    assert issue.is_locked is False and issue.locked_by_id is None
    assert issue.status == "open"  # in_progress -> claimable again
    assert "cancelled by op" in (run.outcome or "")


def test_cancel_leaves_blocked_issue_blocked(db, agent_user, make_issue):
    issue = make_issue()
    issue.is_locked = True
    issue.status = "blocked"
    db.flush()
    run = _run_on(db, agent_user, issue)

    run_control.cancel_run(db, run, actor="op")

    assert run.status == "aborted"
    assert issue.is_locked is False
    assert issue.status == "blocked"  # not silently flipped to open


def test_cancel_run_without_issue_returns_none(db, agent_user):
    run = run_lifecycle.open_run(
        db, session_id=f"s-{uuid.uuid4().hex[:8]}", agent_user_id=agent_user.id, agent_name="t"
    )
    assert run_control.cancel_run(db, run, actor="op") is None
    assert run.status == "aborted"


def test_requeue_reopens_unblocks_and_frees_lock(db, agent_user, make_issue):
    issue = make_issue(state=IssueState.CLOSED)
    issue.is_locked = True
    issue.status = "closed"
    issue.closed_at = datetime.now(timezone.utc)
    db.flush()
    run = _run_on(db, agent_user, issue)

    re = run_control.requeue_run(db, run, actor="op")

    assert re is not None and re.id == issue.id
    assert issue.state == IssueState.OPEN
    assert issue.status == "open"
    assert issue.closed_at is None
    assert issue.is_locked is False


def test_requeue_run_without_issue_returns_none(db, agent_user):
    run = run_lifecycle.open_run(
        db, session_id=f"s-{uuid.uuid4().hex[:8]}", agent_user_id=agent_user.id, agent_name="t"
    )
    assert run_control.requeue_run(db, run, actor="op") is None
