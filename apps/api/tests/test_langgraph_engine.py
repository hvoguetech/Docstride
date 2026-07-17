"""LangGraph runtime (atlas #259 M5) — the spec-refinement graph + engine + waiting/resume.

Offline: the plan proposer + question capture are injected/patched, so we exercise the durable
interrupt→resume machinery (checkpointed human-in-the-loop) without the LLM or a worker.
"""

from __future__ import annotations

import pytest

from app.models.agent_trace import AgentRun


# ── the graph itself (pure, DI'd) ────────────────────────────────────────────────

def test_graph_interrupts_then_resumes():
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command
    from app.services.spec_graph import build_spec_refine_graph

    rounds = {"n": 0}

    def propose(answers):
        rounds["n"] += 1
        return {"enabled": True, "epic": {"title": "Slack"}, "stories": [{"title": "a"}],
                "clarifying_questions": (["Which channel?"] if not answers else [])}

    captured: list = []
    graph = build_spec_refine_graph(propose, captured.extend).compile(checkpointer=MemorySaver())
    cfg = {"configurable": {"thread_id": "t1"}}

    r1 = graph.invoke({"answers": []}, config=cfg)
    assert r1["__interrupt__"][0].value == {"questions": ["Which channel?"]}
    assert captured == ["Which channel?"]                       # questions were persisted

    r2 = graph.invoke(Command(resume=[{"question": "Which channel?", "answer": "#ops"}]), config=cfg)
    assert "__interrupt__" not in r2                            # completed
    assert r2["answers"] == [{"question": "Which channel?", "answer": "#ops"}]
    assert rounds["n"] == 2                                     # re-planned after the answers


# ── the engine (RunEngine adapter) ───────────────────────────────────────────────

def test_engine_waits_then_completes(db, make_spec_doc, monkeypatch):
    from app.services import langgraph_engine, run_engine, spec_planner, spec_questions

    doc = make_spec_doc()
    monkeypatch.setattr(spec_planner, "propose_plan",
                        lambda _db, d, *, answers=None, model=None: {
                            "enabled": True, "epic": {"title": "Slack alerting"}, "stories": [{"title": "a"}],
                            "clarifying_questions": (["Which channel?"] if not answers else [])})
    monkeypatch.setattr(spec_questions, "capture", lambda *a, **k: 0)

    run = AgentRun(status="running", runtime="langgraph", repository_id=doc.repository_id,
                   engine_input={"document_id": str(doc.id)})
    db.add(run); db.flush()

    out = run_engine.resolve_engine("langgraph").execute(db, run)
    assert out.status == "waiting" and out.detail["questions"] == ["Which channel?"]

    out2 = langgraph_engine.resume_run(db, run, [{"question": "Which channel?", "answer": "#ops"}])
    assert out2.status == "completed" and "Slack alerting" in out2.outcome


def test_engine_without_document_fails(db):
    from app.services import run_engine
    run = AgentRun(status="running", runtime="langgraph", engine_input={})
    db.add(run); db.flush()
    out = run_engine.resolve_engine("langgraph").execute(db, run)
    assert out.status == "failed" and "document_id" in out.outcome


# ── entrypoint: a paused graph is marked `waiting`, not closed ───────────────────

@pytest.fixture()
def worker_uses_test_db(db, monkeypatch):
    from app.tasks import agent_tasks
    monkeypatch.setattr(agent_tasks, "SessionLocal", lambda: db)
    monkeypatch.setattr(db, "close", lambda: None)
    return db


def test_entrypoint_marks_run_waiting(db, worker_uses_test_db, make_spec_doc, monkeypatch):
    from app.services import spec_planner, spec_questions
    from app.tasks.agent_tasks import execute_agent_run

    doc = make_spec_doc()
    monkeypatch.setattr(spec_planner, "propose_plan",
                        lambda _db, d, *, answers=None, model=None: {
                            "enabled": True, "epic": {}, "stories": [], "clarifying_questions": ["q?"]})
    monkeypatch.setattr(spec_questions, "capture", lambda *a, **k: 0)

    run = AgentRun(status="running", runtime="langgraph", repository_id=doc.repository_id,
                   engine_input={"document_id": str(doc.id)})
    db.add(run); db.flush()

    res = execute_agent_run(str(run.id))
    assert res["status"] == "waiting"
    db.refresh(run)
    assert run.status == "waiting" and run.ended_at is None     # suspended, not closed
