"""Inngest pipeline runtime (atlas #539 P1.5) — the durable, event-driven PipelineRuntime option (B2).

Config-selected via ``PIPELINE_RUNTIME=inngest`` and gated by ``INNGEST_ENABLED``. A pipeline
launch/resume becomes an Inngest EVENT; an Inngest function then executes the run.

Design — Inngest as durable TRIGGER, our executor as the checkpointer. Because the executor is
already an idempotent DB-cursor state machine (atlas #539: ``cursor`` + ``node_states`` committed per
node, re-entry skips completed nodes), the Inngest function runs the whole node loop in ONE retried
``step.run``. Inngest contributes durable event delivery, automatic retries, and observability; our
executor contributes per-node idempotency + resume-from-cursor. A retry after a crash re-invokes
``execute()``, which resumes from the DB cursor without re-firing completed nodes. Human gates pause
the run (``status='waiting'``) and resume via a fresh ``pipeline/run.resume`` event — mirroring the
inline runtime's re-enqueue-to-resume, not a long-lived ``step.wait_for_event``. (Per-node
``step.run`` memoisation would only duplicate the DB-cursor checkpointer we already have.)

INERT unless ``INNGEST_ENABLED``: the client + functions build lazily, the runtime registers on the
port only when enabled, and the FastAPI serve endpoint mounts only when enabled — so importing this
module never needs the ``inngest`` package to be configured or an Inngest server to exist.

Topology note: Inngest invokes functions over HTTP, so execution happens in whichever process serves
the endpoint. This scaffold mounts on the API app for simplicity; a production rollout should serve
from a dedicated executor process so a long pipeline never blocks an API worker. Tracked as follow-up.
"""

from __future__ import annotations

import logging

from ..core.config import settings
from . import pipeline_runtime

logger = logging.getLogger(__name__)

LAUNCH_EVENT = "pipeline/run.launch"
RESUME_EVENT = "pipeline/run.resume"

_client = None
_functions = None


def _build_client():
    import inngest
    return inngest.Inngest(
        app_id=settings.INNGEST_APP_ID,
        is_production=not settings.INNGEST_DEV,
        event_key=settings.INNGEST_EVENT_KEY or None,
        signing_key=settings.INNGEST_SIGNING_KEY or None,
        api_base_url=settings.INNGEST_BASE_URL or None,
        event_api_base_url=settings.INNGEST_BASE_URL or None,
    )


def get_client():
    """The lazily-built Inngest client (one per process)."""
    global _client
    if _client is None:
        _client = _build_client()
    return _client


def _execute(pipeline_run_id: str) -> dict:
    """The retried step body: run the idempotent executor loop. Safe to re-run — a crashed attempt
    resumes from the DB cursor, skipping already-completed nodes (atlas #539)."""
    from . import pipeline_executor
    pipeline_executor.execute(pipeline_run_id)
    return {"pipeline_run_id": pipeline_run_id}


def build_functions():
    """Define the Inngest function(s) once. A single function triggers on BOTH the launch and resume
    events — both just call ``execute()``, which reads status/cursor and does the right thing."""
    global _functions
    if _functions is not None:
        return _functions
    import inngest

    client = get_client()

    @client.create_function(
        fn_id="pipeline-run",
        name="Execute agent pipeline",
        trigger=[inngest.TriggerEvent(event=LAUNCH_EVENT), inngest.TriggerEvent(event=RESUME_EVENT)],
        retries=settings.INNGEST_MAX_RETRIES,
    )
    def pipeline_run(ctx: "inngest.ContextSync") -> dict:
        pid = (ctx.event.data or {}).get("pipeline_run_id")
        if not pid:
            return {"skipped": "no pipeline_run_id"}
        return ctx.step.run("execute", _execute, pid)

    _functions = [pipeline_run]
    return _functions


class InngestRuntime(pipeline_runtime.PipelineRuntime):
    """Launch/resume by SENDING an Inngest event; the Inngest function does the execution."""

    name = "inngest"

    def _send(self, event_name: str, pipeline_run_id: str) -> None:
        import inngest
        get_client().send_sync(inngest.Event(name=event_name, data={"pipeline_run_id": pipeline_run_id}))

    def launch(self, pipeline_run_id: str) -> None:
        self._send(LAUNCH_EVENT, pipeline_run_id)

    def resume(self, pipeline_run_id: str) -> None:
        self._send(RESUME_EVENT, pipeline_run_id)


def register_if_enabled() -> "InngestRuntime | None":
    """Register the inngest runtime on the PipelineRuntime port iff ``INNGEST_ENABLED``. Idempotent;
    a no-op (returns None) when disabled, so ``PIPELINE_RUNTIME=inngest`` fails safe to inline until
    the runtime is deliberately turned on. Call at API + worker startup."""
    if not settings.INNGEST_ENABLED:
        return None
    rt = InngestRuntime()
    pipeline_runtime.register(rt)
    logger.info("inngest: registered PipelineRuntime (app_id=%s)", settings.INNGEST_APP_ID)
    return rt


def mount(app) -> bool:
    """Mount the Inngest serve endpoint on the FastAPI ``app`` iff ``INNGEST_ENABLED`` (Inngest invokes
    our function over HTTP here). No-op + returns False otherwise."""
    if not settings.INNGEST_ENABLED:
        return False
    import inngest.fast_api

    inngest.fast_api.serve(
        app, get_client(), build_functions(),
        serve_origin=settings.INNGEST_SERVE_ORIGIN or None,
        serve_path=settings.INNGEST_SERVE_PATH or None,
    )
    logger.info("inngest: mounted serve endpoint (%s)", settings.INNGEST_SERVE_PATH or "/api/inngest")
    return True
