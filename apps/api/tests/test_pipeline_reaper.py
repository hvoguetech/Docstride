"""Pipeline crash-recovery backstop (atlas #539) — reconcile_stalled_pipelines.

acks_late + idempotent replay handle the common crash; this sweep re-launches only the residual:
a run stuck 'running' past the timeout with no LIVE in-flight agent run. A heartbeating agent run
(a legitimately long node) must never be falsely re-launched."""

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.models.agent_pipeline import AgentPipeline
from app.models.agent_trace import AgentRun
from app.models.pipeline_run import PipelineRun
from app.tasks import run_reaper as R


@pytest.fixture()
def pipeline(db, support_ws, owner):
    p = AgentPipeline(workspace_id=support_ws.id, name="P", graph={"nodes": [], "edges": []},
                      created_by_id=owner.id)
    db.add(p)
    db.flush()
    return p


def _make_run(db, support_ws, status, updated_ago_secs, node_states=None):
    pr = PipelineRun(
        workspace_id=support_ws.id, pipeline_id=None, status=status, cursor=0,
        node_states=node_states or [], started_by_id=None,
        updated_at=datetime.now(timezone.utc) - timedelta(seconds=updated_ago_secs),
    )
    return pr


@pytest.fixture()
def _no_broker(monkeypatch):
    """Record re-launches instead of enqueueing a real Celery task."""
    launched = []

    class _FakeRuntime:
        def launch(self, pid):
            launched.append(pid)

    from app.services import pipeline_runtime
    monkeypatch.setattr(pipeline_runtime, "resolve_pipeline_runtime", lambda: _FakeRuntime())
    return launched


def test_reaper_ignores_fresh_running_pipeline(db, support_ws, pipeline, _no_broker):
    pr = _make_run(db, support_ws, "running", updated_ago_secs=5)
    pr.pipeline_id = pipeline.id
    db.add(pr); db.flush()
    assert R.reconcile_stalled_pipelines(db) == []
    assert _no_broker == []


def test_reaper_ignores_non_running(db, support_ws, pipeline, _no_broker):
    for status in ("completed", "waiting", "failed", "pending"):
        pr = _make_run(db, support_ws, status, updated_ago_secs=99999)
        pr.pipeline_id = pipeline.id
        db.add(pr); db.flush()
    assert R.reconcile_stalled_pipelines(db) == []
    assert _no_broker == []


def test_reaper_relaunches_stalled_between_nodes(db, support_ws, pipeline, _no_broker):
    # Stuck 'running' past the timeout, no in-flight node (crashed between nodes / lost message).
    pr = _make_run(db, support_ws, "running",
                   updated_ago_secs=settings.PIPELINE_REAPER_TIMEOUT_SECS + 60,
                   node_states=[{"node_id": "a", "status": "completed"}])
    pr.pipeline_id = pipeline.id
    db.add(pr); db.flush()
    revived = R.reconcile_stalled_pipelines(db)
    assert revived == [str(pr.id)]
    assert _no_broker == [str(pr.id)]
    assert pr.status == "pending"


def test_reaper_skips_stalled_with_live_node_run(db, support_ws, pipeline, _no_broker):
    # A legitimately long node: pipeline updated_at is stale, but its in-flight agent run is alive.
    run = AgentRun(workspace_id=support_ws.id, status="running",
                   last_seen=datetime.now(timezone.utc) - timedelta(seconds=5))
    db.add(run); db.flush()
    pr = _make_run(db, support_ws, "running",
                   updated_ago_secs=settings.PIPELINE_REAPER_TIMEOUT_SECS + 60,
                   node_states=[{"node_id": "a", "status": "running", "run_id": str(run.id)}])
    pr.pipeline_id = pipeline.id
    db.add(pr); db.flush()
    assert R.reconcile_stalled_pipelines(db) == []   # alive run → left untouched
    assert _no_broker == []
    assert pr.status == "running"


def test_reaper_relaunches_stalled_with_dead_node_run(db, support_ws, pipeline, _no_broker):
    # The in-flight node's agent run is dead (no heartbeat past the timeout) → re-launch.
    run = AgentRun(workspace_id=support_ws.id, status="running",
                   last_seen=datetime.now(timezone.utc)
                   - timedelta(seconds=settings.RUN_HEARTBEAT_TIMEOUT_SECS + 60))
    db.add(run); db.flush()
    pr = _make_run(db, support_ws, "running",
                   updated_ago_secs=settings.PIPELINE_REAPER_TIMEOUT_SECS + 60,
                   node_states=[{"node_id": "a", "status": "running", "run_id": str(run.id)}])
    pr.pipeline_id = pipeline.id
    db.add(pr); db.flush()
    revived = R.reconcile_stalled_pipelines(db)
    assert revived == [str(pr.id)]
    assert _no_broker == [str(pr.id)]
