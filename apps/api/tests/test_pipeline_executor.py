"""Pipeline executor (atlas #377 lifecycle phase) — topo ordering, the human gate, and the
validation gate on start."""

import pytest
from fastapi import HTTPException

from app.models.agent_pipeline import AgentPipeline
from app.services import pipeline_executor as E


class _Agent:
    def __init__(self, runtime):
        self.runtime = runtime


class _Doc:
    def __init__(self, readiness):
        self.readiness = readiness


def test_topo_order_linear():
    nodes = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
    edges = [{"source": "a", "target": "b"}, {"source": "b", "target": "c"}]
    assert E._topo_order(nodes, edges) == ["a", "b", "c"]


def test_plan_phase_gated_on_spec_approval():
    plan = _Agent("spec_planner")
    # Draft/in-review spec → the Plan phase is gated (returns a reason).
    assert E._gate_before(plan, _Doc("draft")) is not None
    assert E._gate_before(plan, _Doc("in_review")) is not None
    # Approved spec → gate is clear.
    assert E._gate_before(plan, _Doc("agent_ready")) is None


def test_spec_phase_not_gated():
    # A Spec phase (spec_writer) runs without a precondition — it drafts, then a human approves.
    assert E._gate_before(_Agent("spec_writer"), _Doc("draft")) is None


def test_replay_action_fresh_and_gate():
    # No prior state, or a human/approval gate ('waiting') → execute normally.
    assert E._replay_action(None, None) == "run"
    assert E._replay_action("waiting", None) == "run"


def test_replay_action_completed_is_skipped():
    # atlas #539: a node already 'completed' must NOT re-execute (connector double-fire guard).
    assert E._replay_action("completed", None) == "skip"


def test_replay_action_running_reconciles_from_terminal_run():
    # Crash after the node's run finished but before the cursor advanced → adopt the run's outcome,
    # never launch a duplicate.
    for s in ("completed", "failed", "aborted", "stale"):
        assert E._replay_action("running", s) == "reconcile"


def test_replay_action_running_inflight_is_not_rerun():
    # Its run is genuinely still active (concurrent attempt / long node) → don't re-run.
    assert E._replay_action("running", "pending") == "inflight"
    assert E._replay_action("running", "running") == "inflight"


def test_replay_action_running_lost_run_reruns():
    # 'running' placeholder but the AgentRun row never persisted → re-execute cleanly.
    assert E._replay_action("running", None) == "rerun"


def test_replay_action_failed_is_terminal():
    assert E._replay_action("failed", None) == "fail"


def test_start_rejects_invalid_graph(db, support_ws, owner):
    graph = {
        "nodes": [{"id": "a", "data": {"agentKey": "spec_writer"}},
                  {"id": "b", "data": {"agentKey": "reviewer"}}],
        "edges": [{"source": "a", "target": "b"}, {"source": "b", "target": "a"}],  # cycle
    }
    p = AgentPipeline(workspace_id=support_ws.id, name="P", graph=graph, created_by_id=owner.id)
    db.add(p)
    db.flush()
    with pytest.raises(HTTPException) as ei:
        E.start(db, support_ws, p, None, None, owner)
    assert ei.value.status_code == 422
