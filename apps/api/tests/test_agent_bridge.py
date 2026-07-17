"""E2B capture bridge (atlas #259 M5) — stream-json mapper, ingest + completion endpoints,
and coding delegation. Offline: no real orchestrator/E2B; the orchestrator client is disabled."""

from __future__ import annotations

import pytest

from app.models.agent_trace import AgentRun, AgentTraceEvent
from app.services import agent_event_ingest

SECRET = "orch-secret"


# ── pure mapper ──────────────────────────────────────────────────────────────────

def test_map_assistant_text_and_tool_use():
    ev = {"type": "assistant", "message": {"content": [
        {"type": "text", "text": "planning"},
        {"type": "tool_use", "name": "Bash", "input": {"command": "npm test"}},
    ]}}
    rows = agent_event_ingest.map_stream_json_event(ev)
    assert [r["type"] for r in rows] == ["message", "tool_use"]
    assert rows[1]["tool_name"] == "Bash" and rows[1]["payload"] == {"command": "npm test"}


def test_map_tool_result_and_result():
    ev = {"type": "user", "message": {"content": [
        {"type": "tool_result", "content": "exit 1: boom", "is_error": True},
    ]}}
    rows = agent_event_ingest.map_stream_json_event(ev)
    assert rows[0]["type"] == "tool_result" and rows[0]["is_error"] is True
    assert agent_event_ingest.map_stream_json_event({"type": "result", "result": "done"}) == []


# ── ingest endpoint ──────────────────────────────────────────────────────────────

@pytest.fixture()
def secret(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "ORCHESTRATOR_INGEST_SECRET", SECRET)
    from app.services import run_stream
    monkeypatch.setattr(run_stream, "publish", lambda *a, **k: None)


def _run(db, repo) -> AgentRun:
    run = AgentRun(status="running", runtime="coding_agent", agent_name="claude-code-e2b",
                   repository_id=repo.id)
    db.add(run); db.commit(); db.refresh(run)
    return run


def test_agent_events_requires_secret(client, db, repo, secret):
    run = _run(db, repo)
    r = client.post(f"/api/v1/runs/{run.id}/agent-events", json={"events": []})
    assert r.status_code == 401                              # no secret header


def test_agent_events_ingests_rows(client, db, repo, secret):
    run = _run(db, repo)
    events = [
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "hi"},
                                                      {"type": "tool_use", "name": "Read", "input": {"path": "a.py"}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}},
        {"type": "result", "result": "done"},
    ]
    r = client.post(f"/api/v1/runs/{run.id}/agent-events", json={"events": events},
                    headers={"X-Orchestrator-Secret": SECRET})
    assert r.status_code == 200 and r.json()["ingested"] == 3
    types = [e.type for e in db.query(AgentTraceEvent).filter(AgentTraceEvent.run_id == run.id)
             .order_by(AgentTraceEvent.seq).all()]
    assert types == ["message", "tool_use", "tool_result"]


# ── completion endpoint ──────────────────────────────────────────────────────────

def test_agent_completed_closes_run(client, db, repo, secret):
    run = _run(db, repo)
    r = client.post(f"/api/v1/runs/{run.id}/agent-completed",
                    json={"result": "shipped", "is_error": False},
                    headers={"X-Orchestrator-Secret": SECRET})
    assert r.status_code == 200 and r.json()["status"] == "completed"
    db.refresh(run)
    assert run.status == "completed" and run.outcome == "shipped"


def test_agent_completed_resumes_parent_graph(client, db, repo, secret, monkeypatch):
    from app.services import langgraph_engine, run_engine
    parent = AgentRun(status="waiting", runtime="langgraph", repository_id=repo.id,
                      engine_input={"document_id": "x"})
    db.add(parent); db.flush()
    child = AgentRun(status="running", runtime="coding_agent", repository_id=repo.id,
                     engine_input={"prompt": "do it", "resume_run_id": str(parent.id)})
    db.add(child); db.commit(); db.refresh(child)

    monkeypatch.setattr(langgraph_engine, "resume_run",
                        lambda _db, run, val: run_engine.RunOutcome(status="completed", outcome="graph done"))
    r = client.post(f"/api/v1/runs/{child.id}/agent-completed",
                    json={"result": "code done", "is_error": False},
                    headers={"X-Orchestrator-Secret": SECRET})
    assert r.status_code == 200
    assert r.json()["resumed_parent"]["status"] == "completed"


# ── delegation (dispatch a coding run) ───────────────────────────────────────────

def test_dispatch_coding_run_opens_child_and_dispatches(db, repo, monkeypatch):
    from app.services import coding_delegation, orchestrator_client
    seen = {}
    monkeypatch.setattr(orchestrator_client, "dispatch_run",
                        lambda **kw: seen.update(kw) or {"jobId": "j1"})
    run = coding_delegation.dispatch_coding_run(db, repository=repo, prompt="add tests",
                                                resume_run_id="parent-1")
    assert run.runtime == "coding_agent" and run.engine_input["prompt"] == "add tests"
    assert run.engine_input["resume_run_id"] == "parent-1"
    assert seen["run_id"] == str(run.id) and seen["prompt"] == "add tests"
