"""Stale-run reaper — marks abandoned agent runs as ``stale``.

A run stays ``running`` until something explicitly closes it, so a crashed/killed
agent would otherwise show as active forever. Heartbeats and telemetry events bump
``AgentRun.last_seen``; this periodic task flips any still-``running`` run whose
``last_seen`` is older than ``RUN_HEARTBEAT_TIMEOUT_SECS`` to ``stale`` and pushes a
fleet frame so the UI updates live.

Runs on a single schedule via Celery beat (see celery_app.beat_schedule), so it is
NOT per-replica — one sweep per interval regardless of how many API workers exist.
"""

import logging
from datetime import timedelta

from sqlalchemy import func

from ..celery_app import celery
from ..core.config import settings
from ..core.database import SessionLocal
from ..models.agent_trace import AgentRun
from ..services import run_lifecycle, run_stream

logger = logging.getLogger(__name__)


def reap_stale_runs(db, *, timeout_secs: int = None) -> list[str]:
    """Flip timed-out running runs to ``stale``. Returns the affected run ids. Pure
    function (own commit) so it's unit-testable without Celery."""
    timeout_secs = timeout_secs if timeout_secs is not None else settings.RUN_HEARTBEAT_TIMEOUT_SECS
    cutoff = func.now() - timedelta(seconds=timeout_secs)
    stale = (
        db.query(AgentRun)
        .filter(AgentRun.status == "running", AgentRun.last_seen < cutoff)
        .all()
    )
    reaped: list[str] = []
    for run in stale:
        run.status = "stale"
        run.ended_at = func.now()
        reaped.append(str(run.id))
    if not reaped:
        return []
    db.commit()
    # Tell the fleet view each run went stale (best-effort; status change is the source of truth).
    for run in stale:
        try:
            run_stream.publish_fleet(
                {"type": "run_stale", "run_id": str(run.id), "status": "stale"},
                repo_id=run_lifecycle.repo_id_for_run(db, run),
            )
        except Exception:  # pragma: no cover - streaming is non-critical
            pass
    logger.info("run reaper: marked %d run(s) stale", len(reaped))
    return reaped


@celery.task(name="runs.reap_stale")
def reap_stale_runs_task() -> int:
    """Celery entrypoint for the beat schedule. Returns the count reaped."""
    db = SessionLocal()
    try:
        return len(reap_stale_runs(db))
    finally:
        db.close()
