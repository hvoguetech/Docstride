"""Celery entrypoint — execute an agent run in the background, engine-agnostic.

A background agent run (many model turns, sometimes shell commands) must not block an inbound
request, so it lives here. ``execute_agent_run`` is deliberately runtime-agnostic and takes a
**thin payload — the run_id only** (Agents control plane, atlas #259). It rehydrates the whole
run from the DB, resolves the run's :class:`RunEngine` by ``AgentRun.runtime``, and executes it;
the engine reads its kickoff params from ``AgentRun.engine_input``. Adopting a different queue
(Inngest, …) is then a dispatcher swap (see services/agent_dispatcher), not a rewrite here.

Idempotency: Celery is configured ``task_acks_late`` (redeliver on worker crash), so this task
must tolerate re-delivery. A run already in a terminal state is a no-op; the engine's own step
persistence + (later) the LangGraph checkpointer carry finer-grained resume.

SAFETY: engines that run bash / write files (the coding agent) execute wherever this worker
runs. For untrusted repos that belongs on an isolated worker with only the workspace mounted and
no platform secrets in the environment (see app/agent/README.md); the coding-agent tool policy
(allow_bash / allow_write) rides in engine_input so a caller can launch a locked-down agent.
"""

import logging

from ..celery_app import celery
from ..core.database import SessionLocal
from ..services import spec_writer  # noqa: F401 — registers SpecWriterEngine on the port (worker side)
from ..services import agent_task_engine  # noqa: F401 — registers AgentTaskEngine on the port (worker side)
from ..services import reflect_engine  # noqa: F401 — registers ReflectionEngine on the port (worker side)
from ..services import langgraph_engine  # noqa: F401 — registers LangGraphEngine on the port (worker side)
from ..services import preview_provisioning  # noqa: F401 — registers PreviewEngine on the port (worker side)
from ..services import migration_engine  # noqa: F401 — registers MigrationDetectEngine on the port (worker side)
from ..services import migration_provision  # noqa: F401 — registers MigrationProvisionEngine on the port (worker side)
from ..services import migration_transfer  # noqa: F401 — registers MigrationTransferEngine on the port (worker side)
from ..services import migration_codemod  # noqa: F401 — registers MigrationCodemodEngine on the port (worker side)
from ..services import migration_deploy  # noqa: F401 — registers MigrationDeployEngine on the port (worker side)
from ..services import inngest_runtime  # the inngest PipelineRuntime (worker side)

inngest_runtime.register_if_enabled()  # registers the inngest runtime iff INNGEST_ENABLED (no-op otherwise)

logger = logging.getLogger(__name__)

_TERMINAL = ("completed", "failed", "aborted")


def _maybe_trigger_reflection(db, run) -> None:
    """After a task-bearing work run reaches a terminal state, dispatch a ``reflect`` run to
    distill reusable lessons from its trace. Opt-in (``settings.REFLECTION_ENABLED``) and
    best-effort — never affects the source run. Guarded so reflection runs never reflect on
    themselves, and only task-bearing runs (an issue is bound) are reflected on."""
    from ..core.config import settings
    if not getattr(settings, "REFLECTION_ENABLED", False):
        return
    if run.runtime == "reflect" or run.issue_id is None:
        return
    try:
        from ..models.agent_trace import AgentRun
        from ..services import agent_dispatcher
        reflect = AgentRun(
            agent_name="reflector", model=run.model,
            repository_id=run.repository_id, workspace_id=run.workspace_id,
            issue_id=run.issue_id, runtime="reflect",
            engine_input={"source_run_id": str(run.id)}, status="running",
        )
        db.add(reflect)
        db.commit()
        db.refresh(reflect)
        agent_dispatcher.get_dispatcher().dispatch(str(reflect.id))
    except Exception:  # pragma: no cover - reflection is best-effort, never fails the source run
        logger.debug("reflection trigger skipped for run %s", run.id, exc_info=True)


@celery.task(name="agent.execute_agent_run")
def execute_agent_run(run_id: str):
    """Execute the run identified by ``run_id`` through its resolved RunEngine.

    Thin payload by design: everything else (prompt, workdir, tool policy, model, target doc)
    was persisted on the run at launch, so a worker needs nothing but the id.
    """
    from ..models.agent_trace import AgentRun
    from ..services import run_engine, run_lifecycle

    db = SessionLocal()
    try:
        run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
        if run is None:
            logger.error("execute_agent_run: run %s not found", run_id)
            return {"run_id": run_id, "status": "missing"}

        # Idempotency guard: a redelivered task for an already-finished run is a no-op.
        if run.status in _TERMINAL:
            logger.info("execute_agent_run: run %s already %s — skipping", run_id, run.status)
            return {"run_id": run_id, "status": run.status, "skipped": True}

        try:
            engine = run_engine.resolve_engine(run.runtime)
        except ValueError as e:
            logger.error("execute_agent_run: %s", e)
            run_lifecycle.close_run(db, run, status="failed", outcome=str(e)[:2000])
            db.commit()
            return {"run_id": run_id, "status": "failed", "reason": str(e)}

        try:
            outcome = engine.execute(db, run)
        except Exception as e:
            # The engine may already have failed + closed the run itself (the coding agent does,
            # via stream_run). Only close here if it didn't — a second close_run would re-emit
            # the run_completed activity events for each bound bead.
            logger.exception("execute_agent_run: engine %s failed for run %s", run.runtime, run_id)
            if run.status not in _TERMINAL:
                run_lifecycle.close_run(db, run, status="failed", outcome=f"engine error: {e}"[:2000])
                db.commit()
            _maybe_trigger_reflection(db, run)   # lessons from failures are worth capturing too
            return {"run_id": run_id, "status": "failed"}

        # A LangGraph run can PAUSE for a human (interrupt): it's suspended, not finished. Mark it
        # `waiting` (the reaper skips it; it resumes via services.langgraph_engine.resume_run) and
        # do NOT close or reflect — there's no outcome yet.
        if outcome.status == "waiting":
            if run.status == "running":
                run.status = "waiting"
                db.commit()
            return {"run_id": run_id, "status": "waiting", "detail": outcome.detail}

        # Close with the engine's outcome — unless the engine already closed the run (coding
        # agent, via stream_run), in which case re-closing would duplicate its close side effects.
        if run.status not in _TERMINAL:
            run_lifecycle.close_run(db, run, status=outcome.status, outcome=outcome.outcome)
            db.commit()
        _maybe_trigger_reflection(db, run)
        # A reflect run that wrote an Engineering Memory Record (now committed) → enqueue the async
        # refine job (embed + verify + dedup). Decoupled so those stages are retriable + isolated.
        _maybe_refine_engineering_memory(run, outcome)
        logger.info("execute_agent_run %s finished via %s: status=%s",
                    run_id, run.runtime or run_engine.DEFAULT_RUNTIME, run.status)
        return {"run_id": run_id, "status": run.status, "detail": outcome.detail}
    finally:
        db.close()


def _maybe_refine_engineering_memory(run, outcome) -> None:
    """Enqueue the async Engineering Memory refine job for a reflect run that produced a record.
    Best-effort — the record is already committed, so a lost enqueue just skips refinement."""
    if getattr(run, "runtime", None) != "reflect":
        return
    detail = getattr(outcome, "detail", None)
    doc_id = detail.get("record_document_id") if isinstance(detail, dict) else None
    if not doc_id:
        return
    try:
        refine_engineering_memory.delay(str(doc_id))
    except Exception:  # pragma: no cover - enqueue is best-effort
        logger.debug("failed to enqueue EM refine for %s", doc_id, exc_info=True)


@celery.task(name="agent.refine_engineering_memory")
def refine_engineering_memory(document_id: str):
    """Async follow-up to a written Engineering Memory Record (atlas #527): embed for retrieval,
    verify claims against the diff, dedup units. Retriable + isolated from the reflect run."""
    from ..services import engineering_memory as em
    db = SessionLocal()
    try:
        result = em.refine_record(db, document_id)
        logger.info("refine_engineering_memory %s: %s", document_id, result)
        return {"document_id": document_id, "result": result}
    finally:
        db.close()


@celery.task(name="agent.execute_pipeline")
def execute_pipeline(pipeline_run_id: str):
    """Run one agent pipeline (atlas #377): walk the graph in topological order and dispatch each
    node's agent through its RunEngine, pausing at human gates. Thin payload — everything rehydrates
    from the PipelineRun row (incl. the cursor for pause/resume)."""
    from ..services import pipeline_executor
    pipeline_executor.execute(pipeline_run_id)
    return {"pipeline_run_id": pipeline_run_id}
