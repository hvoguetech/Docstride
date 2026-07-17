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


def _run_graph(db: Session, run: AgentRun, *, initial: Optional[dict] = None,
               resume=None) -> run_engine.RunOutcome:
    from langgraph.types import Command

    from ..models.document import Document
    from . import spec_planner, spec_questions
    from .spec_graph import build_spec_refine_graph

    params = run.engine_input or {}
    doc_id = params.get("document_id")
    document = db.query(Document).filter(Document.id == doc_id).first() if doc_id else None
    if document is None:
        return run_engine.RunOutcome(status="failed",
                                     outcome="langgraph run has no resolvable document_id")

    graph = build_spec_refine_graph(
        propose=lambda answers: spec_planner.propose_plan(db, document, answers=answers,
                                                          model=params.get("model") or run.model),
        capture=lambda qs: spec_questions.capture(db, document, qs, "spec_planner"),
    ).compile(checkpointer=_checkpointer())

    config = {"configurable": {"thread_id": str(run.id)}}
    payload = Command(resume=resume) if resume is not None else (initial or {"answers": params.get("answers") or []})
    result = graph.invoke(payload, config=config)

    intr = result.get("__interrupt__")
    if intr:
        value = intr[0].value if isinstance(intr, (list, tuple)) else getattr(intr, "value", {}) or {}
        return run_engine.RunOutcome(
            status="waiting",
            outcome="Awaiting answers to clarifying questions",
            detail={"questions": (value or {}).get("questions", [])},
        )

    plan = result.get("plan") or {}
    return run_engine.RunOutcome(status="completed", outcome=_summary(plan), detail={"plan": plan})


class LangGraphEngine(run_engine.RunEngine):
    runtime = "langgraph"

    def execute(self, db: Session, run: AgentRun) -> run_engine.RunOutcome:
        return _run_graph(db, run, initial={"answers": (run.engine_input or {}).get("answers") or []})


def resume_run(db: Session, run: AgentRun, answers) -> run_engine.RunOutcome:
    """Resume a paused (``waiting``) LangGraph run from its checkpoint with ``answers``
    (``[{question, answer}]``). May pause again (another round → ``waiting``) or complete."""
    return _run_graph(db, run, resume=answers)


register = run_engine.register(LangGraphEngine())
