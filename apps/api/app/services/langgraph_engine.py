"""LangGraphEngine — durable, resumable, interruptible agent graphs on the RunEngine port (M5).

The ``langgraph`` runtime. Unlike the other engines (which run a job to completion), a LangGraph
run can **pause**: when its graph hits a human-in-the-loop ``interrupt`` it checkpoints its full
state and returns ``status="waiting"`` — the run is suspended, not closed. A human then answers
(the existing spec-questions API), and ``resume_run`` continues the graph from its checkpoint with
those answers, in place, with all prior context intact.

First graph wired: spec refinement (services/spec_graph) — the spec_questions loop as one durable
graph instead of stateless re-launched runs. ``thread_id = run_id`` keys the checkpoint.

Checkpointer: a Postgres saver makes a paused graph resumable on ANY worker (state in Postgres);
without it (tests / single-process) an in-process MemorySaver singleton still gives correct
interrupt/resume within one process. See ``_checkpointer``.

Registered on the port from its own module (self-registers via ``run_engine.register``) so it
needs no edit to run_engine.py; imported by the worker (tasks.agent_tasks) + the answer path.
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.agent_trace import AgentRun
from . import run_engine

logger = logging.getLogger(__name__)


# One process-wide in-memory checkpointer: correct interrupt/resume WITHIN a process (enough for
# tests + eager/single-worker). For cross-worker durability set LANGGRAPH_POSTGRES_CHECKPOINTER
# and the saver persists to Postgres so any worker can resume a paused graph.
_MEM_CHECKPOINTER = None
_PG_CHECKPOINTER = None


def _checkpointer():
    global _MEM_CHECKPOINTER, _PG_CHECKPOINTER
    if getattr(settings, "LANGGRAPH_POSTGRES_CHECKPOINTER", False) and settings.DATABASE_URL:
        if _PG_CHECKPOINTER is None:
            try:
                from psycopg import Connection
                from langgraph.checkpoint.postgres import PostgresSaver
                conn = Connection.connect(settings.DATABASE_URL, autocommit=True)
                saver = PostgresSaver(conn)
                saver.setup()          # idempotent: creates the checkpoint tables if absent
                _PG_CHECKPOINTER = saver
            except Exception:  # pragma: no cover - fall back rather than fail the run
                logger.warning("langgraph: Postgres checkpointer unavailable; using in-memory", exc_info=True)
        if _PG_CHECKPOINTER is not None:
            return _PG_CHECKPOINTER
    if _MEM_CHECKPOINTER is None:
        from langgraph.checkpoint.memory import MemorySaver
        _MEM_CHECKPOINTER = MemorySaver()
    return _MEM_CHECKPOINTER


def _summary(plan: dict) -> str:
    if not plan or not plan.get("enabled", True):
        return "Spec refinement paused/disabled."
    epic = ((plan.get("epic") or {}).get("title") or "").strip() or "(untitled epic)"
    n = len(plan.get("stories") or [])
    return f"Refined plan: epic “{epic}” with {n} user stor{'y' if n == 1 else 'ies'}."


def _build_graph(db: Session, run: AgentRun, params: dict):
    """Select + build the graph for this run. ``engine_input.graph`` = "spec_refine" (default,
    the spec-questions loop) or "coding" (delegate to a `claude -p` E2B run). Returns
    ``(uncompiled_graph, error)``."""
    kind = params.get("graph", "spec_refine")

    if kind == "coding":
        from ..models.repository import Repository
        from .coding_delegation import make_coding_node
        from .coding_graph import build_coding_graph
        repository = db.query(Repository).filter(Repository.id == run.repository_id).first()
        if repository is None:
            return None, "coding graph run has no resolvable repository"
        node = make_coding_node(db, repository, graph_run=run, agent_user_id=run.agent_user_id)
        return build_coding_graph(node), None

    from ..models.document import Document
    from . import spec_planner, spec_questions
    from .spec_graph import build_spec_refine_graph
    doc_id = params.get("document_id")
    document = db.query(Document).filter(Document.id == doc_id).first() if doc_id else None
    if document is None:
        return None, "langgraph run has no resolvable document_id"
    graph = build_spec_refine_graph(
        propose=lambda answers: spec_planner.propose_plan(db, document, answers=answers,
                                                          model=params.get("model") or run.model),
        capture=lambda qs: spec_questions.capture(db, document, qs, "spec_planner"),
    )
    return graph, None


def _initial_state(params: dict) -> dict:
    if params.get("graph") == "coding":
        return {"prompt": params.get("prompt") or ""}
    return {"answers": params.get("answers") or []}


def _completed_outcome(params: dict, result: dict) -> run_engine.RunOutcome:
    if params.get("graph") == "coding":
        cr = result.get("coding_result") or {}
        ok = not cr.get("is_error")
        return run_engine.RunOutcome(
            status="completed" if ok else "failed",
            outcome=(cr.get("result") or "Coding run finished.")[:2000],
            detail={"coding_run_id": result.get("coding_run_id"), "coding_result": cr},
        )
    plan = result.get("plan") or {}
    return run_engine.RunOutcome(status="completed", outcome=_summary(plan), detail={"plan": plan})


def _run_graph(db: Session, run: AgentRun, *, resume=None) -> run_engine.RunOutcome:
    from langgraph.types import Command

    params = run.engine_input or {}
    graph, err = _build_graph(db, run, params)
    if graph is None:
        return run_engine.RunOutcome(status="failed", outcome=err)
    compiled = graph.compile(checkpointer=_checkpointer())

    config = {"configurable": {"thread_id": str(run.id)}}
    payload = Command(resume=resume) if resume is not None else _initial_state(params)
    result = compiled.invoke(payload, config=config)

    intr = result.get("__interrupt__")
    if intr:
        value = intr[0].value if isinstance(intr, (list, tuple)) else getattr(intr, "value", {}) or {}
        value = value or {}
        summary = ("Awaiting answers to clarifying questions" if "questions" in value
                   else "Delegated to a coding run")
        return run_engine.RunOutcome(status="waiting", outcome=summary, detail=value)

    return _completed_outcome(params, result)


class LangGraphEngine(run_engine.RunEngine):
    runtime = "langgraph"

    def execute(self, db: Session, run: AgentRun) -> run_engine.RunOutcome:
        return _run_graph(db, run)


def resume_run(db: Session, run: AgentRun, resume_value) -> run_engine.RunOutcome:
    """Resume a paused (``waiting``) LangGraph run from its checkpoint with ``resume_value``
    (clarifying answers, or a coding run's result). May pause again (→ ``waiting``) or complete."""
    return _run_graph(db, run, resume=resume_value)


def resume_and_apply(db: Session, run: AgentRun, resume_value) -> run_engine.RunOutcome:
    """Resume ``run`` and apply the outcome to ``run.status`` (waiting → running → terminal).
    Shared by the completion callback (api/agent_bridge) and the reconcile reaper. Caller commits."""
    from . import run_lifecycle
    outcome = resume_run(db, run, resume_value)
    if run.status == "waiting":
        run.status = "running"                 # un-pause so close_run (running-only) can transition it
    if outcome.status == "waiting":
        run.status = "waiting"
    elif run.status not in ("completed", "failed", "aborted"):
        run_lifecycle.close_run(db, run, status=outcome.status, outcome=outcome.outcome)
    return outcome


register = run_engine.register(LangGraphEngine())
