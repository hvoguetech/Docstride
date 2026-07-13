"""Celery task — run the coding agent in the background and stream it to the run timeline.

A coding-agent run is long-lived (many model turns + shell commands) and must not block an
inbound request, so it lives here. The task opens its own DB session (it runs in a worker),
opens/adopts a run, and streams every step via ``coding_agent_runner`` — the run inspector
picks it up live over SSE.

SAFETY: ``run_bash`` / file writes execute wherever this worker runs. For untrusted repos
this task belongs in an isolated worker/container with only the workspace mounted and no
platform secrets in the environment (see app/agent/README.md). ``allow_bash``/``allow_write``
are passed through so a caller can run a locked-down (read-only) agent.
"""

import logging

from ..agent import AgentConfig
from ..celery_app import celery
from ..core.database import SessionLocal

logger = logging.getLogger(__name__)


@celery.task(name="agent.run_coding_agent", bind=True)
def run_coding_agent(
    self,
    run_id: str,
    prompt: str,
    workdir: str,
    *,
    model: str = None,
    allow_write: bool = True,
    allow_bash: bool = True,
):
    """Stream a coding-agent run against an already-opened AgentRun.

    The caller (an API endpoint) opens the run first and hands us its id, so the response can
    return the run id immediately and the UI can subscribe to the stream before we start.
    """
    from ..models.agent_trace import AgentRun
    from ..services import coding_agent_runner

    db = SessionLocal()
    try:
        run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
        if run is None:
            logger.error("run_coding_agent: run %s not found", run_id)
            return {"run_id": run_id, "status": "missing"}
        config = AgentConfig(
            workdir=workdir, model=model, allow_write=allow_write, allow_bash=allow_bash,
        )
        result = coding_agent_runner.stream_run(db, run=run, prompt=prompt, config=config)
        logger.info("run_coding_agent %s finished: %d steps, stop=%s",
                    run_id, result.steps, result.stop_reason)
        return {"run_id": run_id, "status": "completed", "steps": result.steps,
                "stop_reason": result.stop_reason}
    except Exception:
        # stream_run already recorded an error row + failed the run before re-raising.
        logger.exception("run_coding_agent failed for run %s", run_id)
        return {"run_id": run_id, "status": "failed"}
    finally:
        db.close()
