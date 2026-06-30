"""Agent liveness: heartbeat endpoint, last_seen bumps, the stale-run reaper, and the
run_stream fan-out routing (memory mode + redis-disabled fallback).
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.models.agent_trace import AgentRun
from app.services import run_lifecycle, run_stream
from app.tasks.run_reaper import reap_stale_runs


def _run(db, *, status="running", last_seen=None, agent_name="agent-x"):
    r = AgentRun(agent_name=agent_name, status=status)
    if last_seen is not None:
        r.last_seen = last_seen
    db.add(r)
    db.flush()
    return r


def _ago(secs):
    return datetime.now(timezone.utc) - timedelta(seconds=secs)


# ── heartbeat endpoint ───────────────────────────────────────────────────────

def test_heartbeat_bumps_last_seen(client, db):
    run = _run(db, last_seen=_ago(600))
    before = run.last_seen
    resp = client.post(f"/api/v1/runs/{run.id}/heartbeat")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "running"
    db.refresh(run)
    assert run.last_seen > before          # advanced to ~now


def test_heartbeat_404_for_unknown_run(client):
    import uuid
    assert client.post(f"/api/v1/runs/{uuid.uuid4()}/heartbeat").status_code == 404


def test_heartbeat_does_not_resurrect_closed_run(client, db):
    """A heartbeat on a completed run leaves status + last_seen untouched."""
    run = _run(db, status="completed", last_seen=_ago(600))
    stamp = run.last_seen
    resp = client.post(f"/api/v1/runs/{run.id}/heartbeat")
    assert resp.status_code == 200
    assert resp.json()["status"] == "completed"
    db.refresh(run)
    assert run.last_seen == stamp           # touch_run no-ops on non-running


def test_touch_run_noop_when_not_running(db):
    run = _run(db, status="failed", last_seen=_ago(600))
    stamp = run.last_seen
    run_lifecycle.touch_run(db, run)
    db.flush()
    assert run.last_seen == stamp


# ── reaper ───────────────────────────────────────────────────────────────────

def test_reaper_marks_timed_out_running_run_stale(db):
    stale_run = _run(db, status="running", last_seen=_ago(10 * 60))   # 10 min idle
    reaped = reap_stale_runs(db, timeout_secs=300)                    # 5 min cutoff
    assert str(stale_run.id) in reaped
    db.refresh(stale_run)
    assert stale_run.status == "stale"
    assert stale_run.ended_at is not None


def test_reaper_spares_fresh_running_run(db):
    fresh = _run(db, status="running", last_seen=_ago(5))
    reaped = reap_stale_runs(db, timeout_secs=300)
    assert str(fresh.id) not in reaped
    db.refresh(fresh)
    assert fresh.status == "running"


def test_reaper_ignores_already_closed_runs(db):
    done = _run(db, status="completed", last_seen=_ago(10 * 60))
    reaped = reap_stale_runs(db, timeout_secs=300)
    assert str(done.id) not in reaped
    db.refresh(done)
    assert done.status == "completed"        # never touches a terminal run


# ── run_stream fan-out (memory mode / redis disabled) ────────────────────────

def test_run_stream_memory_roundtrip(monkeypatch):
    """In memory mode, publish delivers to a local subscriber's queue (run + fleet)."""
    monkeypatch.setattr(run_stream.settings, "RUN_STREAM_FANOUT", "memory", raising=False)
    rq = run_stream.subscribe("run-1")
    fq = run_stream.subscribe_fleet()
    try:
        run_stream.publish("run-1", {"type": "tool_use"}, repo_id="repo-9")
        got_run = rq.get_nowait()
        got_fleet = fq.get_nowait()
        assert got_run["type"] == "tool_use"
        assert got_fleet["type"] == "tool_use"
        assert got_fleet["_repo_id"] == "repo-9"      # fleet copy is tenant-tagged
    finally:
        run_stream.unsubscribe("run-1", rq)
        run_stream.unsubscribe_fleet(fq)


def test_emit_returns_false_in_memory_mode(monkeypatch):
    """_emit short-circuits (no Redis) so _route falls back to in-process delivery."""
    monkeypatch.setattr(run_stream.settings, "RUN_STREAM_FANOUT", "memory", raising=False)
    assert run_stream._emit("run-1", {"x": 1}) is False
