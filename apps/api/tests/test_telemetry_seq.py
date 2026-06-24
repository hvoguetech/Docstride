"""AgentTraceEvent seq allocation + per-run uniqueness (bead ...-bh8).

seq was allocated read-then-insert with no lock and (in the live path) via count(), so
concurrent/retried hook POSTs could collide on (run_id, seq), and a count() after
ingest_transcript deleted rows reused a still-live seq. The ingest paths now serialize
allocation per-run (FOR UPDATE on the run row) and _next_seq uses max+1; a UNIQUE
(run_id, seq) index is the hard backstop. True multi-connection concurrency can't be
exercised under the single-connection savepoint harness, so these pin the two
deterministic guarantees: max+1 gap-safety and the uniqueness constraint.

Real-Postgres savepoint harness (conftest.py).
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.api.telemetry import _next_seq
from app.models.agent_trace import AgentTraceEvent
from app.services import run_lifecycle


def _run(db, agent_user):
    return run_lifecycle.open_run(
        db,
        session_id=f"seq-{uuid.uuid4().hex[:8]}",
        agent_user_id=agent_user.id,
        agent_name="t",
    )


def _event(db, run, seq):
    ev = AgentTraceEvent(run_id=run.id, seq=seq, type="tool_use", role="tool")
    db.add(ev)
    db.flush()
    return ev


def test_next_seq_zero_on_empty_run(db, agent_user):
    run = _run(db, agent_user)
    assert _next_seq(db, run.id) == 0


def test_next_seq_is_max_plus_one_not_count(db, agent_user):
    run = _run(db, agent_user)
    for s in (0, 1, 2):
        _event(db, run, s)
    # Delete the middle row: count() would now be 2 and reuse the still-live seq 2
    # (collision); max+1 is gap-safe and returns 3. This is the exact post-ingest race.
    db.delete(db.query(AgentTraceEvent).filter_by(run_id=run.id, seq=1).one())
    db.flush()
    assert _next_seq(db, run.id) == 3


def test_seq_unique_per_run_enforced(db, agent_user):
    run = _run(db, agent_user)
    _event(db, run, 0)
    db.add(AgentTraceEvent(run_id=run.id, seq=0, type="tool_use", role="tool"))
    with pytest.raises(IntegrityError):
        db.flush()


def test_seq_may_repeat_across_runs(db, agent_user):
    r1, r2 = _run(db, agent_user), _run(db, agent_user)
    _event(db, r1, 0)
    _event(db, r2, 0)  # same seq, different run — allowed (uniqueness is per-run)
