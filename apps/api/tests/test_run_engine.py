"""RunEngine port + AgentDispatcher + engine-agnostic entrypoint (atlas #259, M1).

Offline: the two real runtimes (coding agent, spec assistant) are patched at their service
boundary so we exercise the port's own logic — engine resolution, rehydration from
``engine_input``, outcome → run-close, idempotency on redelivery, and thin dispatch — without a
model call or a worker session.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.models.agent_trace import AgentRun
from app.services import run_engine
from app.services.run_engine import CodingAgentEngine, SpecAgentEngine, RunOutcome


# ── registry / resolution ────────────────────────────────────────────────────────

def test_resolve_known_runtimes():
    assert isinstance(run_engine.resolve_engine("coding_agent"), CodingAgentEngine)
    assert isinstance(run_engine.resolve_engine("spec_agent"), SpecAgentEngine)


def test_resolve_none_falls_back_to_default():
    # A legacy/unlabelled run resolves to the coding agent (the only pre-port background run).
    assert run_engine.resolve_engine(None).runtime == run_engine.DEFAULT_RUNTIME


def test_resolve_unavailable_or_unknown_raises():
    with pytest.raises(ValueError):
        run_engine.resolve_engine("langgraph")   # recognized but not shipped yet
    with pytest.raises(ValueError):
        run_engine.resolve_engine("nope")


# ── CodingAgentEngine — rehydrates from engine_input, delegates to stream_run ──────

def test_coding_engine_rehydrates_and_delegates(db, monkeypatch):
    from app.services import coding_agent_runner

    seen = {}

    def fake_stream_run(_db, *, run, prompt, config, **kw):
        seen["prompt"] = prompt
        seen["workdir"] = config.workdir
        seen["allow_bash"] = config.allow_bash
        return SimpleNamespace(text="all done", steps=3, stop_reason="end_turn")

    monkeypatch.setattr(coding_agent_runner, "stream_run", fake_stream_run)

    run = AgentRun(status="running", runtime="coding_agent",
                   engine_input={"prompt": "do it", "workdir": "/tmp/co", "allow_bash": True})
    db.add(run); db.flush()

    outcome = CodingAgentEngine().execute(db, run)
    assert seen == {"prompt": "do it", "workdir": "/tmp/co", "allow_bash": True}
    assert outcome.status == "completed" and outcome.outcome == "all done"
    assert outcome.detail == {"steps": 3, "stop_reason": "end_turn"}


# ── SpecAgentEngine — wraps spec_agent.chat (behaviour-identical, propose-only) ────

def test_spec_engine_wraps_chat(db, make_spec_doc, monkeypatch):
    from app.services import spec_agent

    doc = make_spec_doc()
    monkeypatch.setattr(spec_agent, "chat", lambda *a, **k: {
        "reply": "here's a tweak", "proposed_content": "# revised",
        "resolved_refs": [], "enabled": True,
    })
    run = AgentRun(status="running", runtime="spec_agent",
                   engine_input={"document_id": str(doc.id), "messages": [{"role": "user", "content": "hi"}]})
    db.add(run); db.flush()

    outcome = SpecAgentEngine().execute(db, run)
    assert outcome.status == "completed" and outcome.outcome == "here's a tweak"
    assert outcome.detail["proposed_content"] == "# revised"


def test_spec_engine_without_document_fails_soft(db):
    run = AgentRun(status="running", runtime="spec_agent", engine_input={})
    db.add(run); db.flush()
    outcome = SpecAgentEngine().execute(db, run)
    assert outcome.status == "failed" and "document_id" in outcome.outcome


# ── engine-agnostic entrypoint — execute_agent_run(run_id) ─────────────────────────

@pytest.fixture()
def worker_uses_test_db(db, monkeypatch):
    """Route the entrypoint's own SessionLocal to the test's transactional session (and keep
    its finally-close from tearing that session down)."""
    from app.tasks import agent_tasks
    monkeypatch.setattr(agent_tasks, "SessionLocal", lambda: db)
    monkeypatch.setattr(db, "close", lambda: None)
    return db


def test_entrypoint_runs_engine_and_closes(db, worker_uses_test_db, monkeypatch):
    from app.tasks.agent_tasks import execute_agent_run
    from app.services import coding_agent_runner

    # A fake engine result that does NOT self-close, so we prove the entrypoint closes it.
    monkeypatch.setattr(coding_agent_runner, "stream_run",
                        lambda _db, *, run, prompt, config, **kw:
                        SimpleNamespace(text="ok", steps=1, stop_reason="end_turn"))

    run = AgentRun(status="running", runtime="coding_agent",
                   engine_input={"prompt": "hi", "workdir": "/tmp"})
    db.add(run); db.flush()

    res = execute_agent_run(str(run.id))
    assert res["status"] == "completed"
    db.refresh(run)
    assert run.status == "completed" and run.outcome == "ok"


def test_entrypoint_idempotent_on_terminal_run(db, worker_uses_test_db, monkeypatch):
    from app.tasks.agent_tasks import execute_agent_run
    from app.services import coding_agent_runner

    called = {"n": 0}
    monkeypatch.setattr(coding_agent_runner, "stream_run",
                        lambda *a, **k: called.__setitem__("n", called["n"] + 1))

    run = AgentRun(status="completed", runtime="coding_agent", engine_input={"prompt": "x"})
    db.add(run); db.flush()

    res = execute_agent_run(str(run.id))
    assert res["skipped"] is True and res["status"] == "completed"
    assert called["n"] == 0   # a redelivered task never re-runs a finished run


def test_entrypoint_unknown_runtime_fails_run(db, worker_uses_test_db):
    from app.tasks.agent_tasks import execute_agent_run

    run = AgentRun(status="running", runtime="langgraph", engine_input={})
    db.add(run); db.flush()

    res = execute_agent_run(str(run.id))
    assert res["status"] == "failed"
    db.refresh(run)
    assert run.status == "failed"


def test_entrypoint_missing_run(worker_uses_test_db):
    from app.tasks.agent_tasks import execute_agent_run
    res = execute_agent_run("00000000-0000-0000-0000-000000000000")
    assert res["status"] == "missing"


# ── dispatcher port — thin run_id-only handoff ─────────────────────────────────────

def test_celery_dispatcher_enqueues_run_id_only(monkeypatch):
    from app.tasks import agent_tasks
    from app.services.agent_dispatcher import CeleryDispatcher

    calls = []
    monkeypatch.setattr(agent_tasks.execute_agent_run, "delay",
                        lambda *a, **k: calls.append((a, k)))
    CeleryDispatcher().dispatch("run-123")
    assert calls == [(("run-123",), {})]


def test_inline_dispatcher_runs_entrypoint(monkeypatch):
    from app.tasks import agent_tasks
    from app.services.agent_dispatcher import InlineDispatcher

    calls = []
    monkeypatch.setattr(agent_tasks.execute_agent_run, "run",
                        lambda *a, **k: calls.append((a, k)))
    InlineDispatcher().dispatch("run-9")
    assert calls == [(("run-9",), {})]
