"""Fleet SSE multi-tenant frame scoping (7i5.8).

GET /fleet/stream mirrors EVERY run's events + lifecycle frames onto one global fleet
topic; without scoping a subscriber saw other tenants' run_ids, issue numbers, repo
slugs, and even tool preview text. Frames are now tagged with their owning repo_id (in
run_stream) and the stream drops frames the caller can't access (fail-closed). The SSE
generator can't be exercised under the harness, so these pin its two testable pieces:
the access decision and the broker tagging, plus repo attribution for a run.

Real-Postgres savepoint harness (conftest.py) for repo_id_for_run.
"""

import uuid

from app.api.fleet import _fleet_frame_allowed
from app.services import run_stream, run_lifecycle


# ── access decision (fail-closed) ──────────────────────────────────────────

def test_frame_allowed_when_repo_accessible():
    assert _fleet_frame_allowed({"type": "x", "_repo_id": "r1"}, {"r1", "r2"}) is True


def test_frame_denied_when_repo_not_accessible():
    assert _fleet_frame_allowed({"type": "x", "_repo_id": "r9"}, {"r1"}) is False


def test_untagged_frame_denied_fail_closed():
    # No _repo_id -> we can't attribute it to a tenant -> drop (never leak).
    assert _fleet_frame_allowed({"type": "x"}, {"r1"}) is False


def test_no_accessible_repos_denies_all():
    assert _fleet_frame_allowed({"type": "x", "_repo_id": "r1"}, set()) is False


# ── broker tagging (fleet copy only) ────────────────────────────────────────

def test_publish_fleet_tags_repo_id():
    q = run_stream.subscribe_fleet()
    try:
        run_stream.publish_fleet({"type": "lock_released"}, repo_id="repo-abc")
        assert q.get_nowait()["_repo_id"] == "repo-abc"
    finally:
        run_stream.unsubscribe_fleet(q)


def test_publish_fleet_untagged_has_no_repo_key():
    q = run_stream.subscribe_fleet()
    try:
        run_stream.publish_fleet({"type": "run_opened"})
        assert "_repo_id" not in q.get_nowait()  # -> dropped fail-closed by the stream
    finally:
        run_stream.unsubscribe_fleet(q)


def test_publish_tags_fleet_copy_not_run_copy():
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    fleet_q = run_stream.subscribe_fleet()
    run_q = run_stream.subscribe(run_id)
    try:
        run_stream.publish(run_id, {"type": "ev"}, repo_id="repo-xyz")
        assert fleet_q.get_nowait()["_repo_id"] == "repo-xyz"  # fleet copy tagged
        assert "_repo_id" not in run_q.get_nowait()            # inspector copy unchanged
    finally:
        run_stream.unsubscribe_fleet(fleet_q)
        run_stream.unsubscribe(run_id, run_q)


# ── repo attribution for a run ──────────────────────────────────────────────

def test_repo_id_for_run_bound_issue(db, agent_user, make_issue):
    issue = make_issue()
    run = run_lifecycle.open_run(
        db, session_id=f"s-{uuid.uuid4().hex[:8]}", agent_user_id=agent_user.id, agent_name="t"
    )
    run_lifecycle.bind_bead(db, run, issue=issue)
    assert run_lifecycle.repo_id_for_run(db, run) == issue.repository_id


def test_repo_id_for_run_unbound_is_none(db, agent_user):
    run = run_lifecycle.open_run(
        db, session_id=f"s-{uuid.uuid4().hex[:8]}", agent_user_id=agent_user.id, agent_name="t"
    )
    assert run_lifecycle.repo_id_for_run(db, run) is None
