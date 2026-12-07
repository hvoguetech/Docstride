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


CLAIM_LOCK_PREFIX = "Claimed by "   # lock_reason written by the agent claim (api/agent.py)


def _release(db, issue, *, event: str, note: str) -> None:
    from ..services.activity_log import record_event
    holder = issue.locked_by_id
    issue.is_locked = False
    issue.locked_by_id = None
    issue.locked_at = None
    issue.lock_reason = None
    if issue.status == "in_progress":        # back to claimable; a 'blocked' issue stays blocked
        from ..services.issue_status import set_status
        set_status(db, issue, "open", note=note[:200] if note else "Claim released", record=False)
    try:
        record_event(db, event, issue=issue, actor="platform", actor_id=None,
                     old_value=str(holder) if holder else None, comment=note)
    except Exception:  # pragma: no cover - audit is best-effort
        logger.debug("lock release audit skipped", exc_info=True)


def release_abandoned_locks(db, *, grace_secs: int = None, orphan_secs: int = None) -> list[str]:
    """Free claim locks whose agent stopped reporting (agent-safety hardening C).

    1. A stale run silent for ``grace_secs`` frees the locks on its issues — only locks held by that
       run's agent, and only if the agent has no other live run on the issue.
    2. A claim lock (``lock_reason`` "Claimed by …") older than ``orphan_secs`` with no live run by
       its holder is freed too (agents that never opened a run).
    Human manual locks are never touched. Returns the freed issue ids. Own commit."""
    from ..models.issue import Issue
    from ..models.agent_trace import RunBead
    grace_secs = grace_secs if grace_secs is not None else settings.LOCK_RELEASE_GRACE_SECS
    orphan_secs = orphan_secs if orphan_secs is not None else settings.ORPHAN_LOCK_SECS

    def _issue_ids(run) -> set:
        ids = {run.issue_id} if run.issue_id else set()
        ids |= {r[0] for r in db.query(RunBead.issue_id).filter(RunBead.run_id == run.id).all() if r[0]}
        return ids

    def _live_run(user_id, issue_id) -> bool:
        q = db.query(AgentRun.id).filter(AgentRun.agent_user_id == user_id, AgentRun.status == "running")
        direct = q.filter(AgentRun.issue_id == issue_id).first()
        via_bead = (q.join(RunBead, RunBead.run_id == AgentRun.id)
                    .filter(RunBead.issue_id == issue_id).first())
        return bool(direct or via_bead)

    freed: list = []
    cutoff = func.now() - timedelta(seconds=grace_secs)
    silent = (db.query(AgentRun)
              .filter(AgentRun.status == "stale", AgentRun.last_seen < cutoff,
                      AgentRun.agent_user_id.isnot(None))
              .all())
    for run in silent:
        for iid in _issue_ids(run):
            issue = db.query(Issue).filter(Issue.id == iid).with_for_update().first()
            if (issue is None or not issue.is_locked or issue.locked_by_id != run.agent_user_id
                    or _live_run(run.agent_user_id, iid)):
                continue
            last = run.last_seen.isoformat() if run.last_seen else "unknown"
            _release(db, issue, event="lock_released_stale",
                     note=f"Released: the agent stopped reporting (last seen {last}).")
            freed.append(issue)

    ocutoff = func.now() - timedelta(seconds=orphan_secs)
    orphans = (db.query(Issue)
               .filter(Issue.is_locked.is_(True), Issue.locked_at < ocutoff,
                       Issue.lock_reason.like(f"{CLAIM_LOCK_PREFIX}%"))
               .with_for_update().all())
    for issue in orphans:
        if issue in freed or _live_run(issue.locked_by_id, issue.id):
            continue
        _release(db, issue, event="lock_released_orphan",
                 note="Released: claimed but no agent has reported on it for a day.")
        freed.append(issue)

    if not freed:
        return []
    db.commit()
    for issue in freed:
        try:
            run_stream.publish_fleet({"type": "lock_released", "issue_id": str(issue.id)},
                                     repo_id=issue.repository_id)
        except Exception:  # pragma: no cover - streaming is non-critical
            pass
    logger.info("run reaper: released %d abandoned lock(s)", len(freed))
    return [str(i.id) for i in freed]


@celery.task(name="runs.reap_stale")
def reap_stale_runs_task() -> int:
    """Celery entrypoint for the beat schedule. Returns the count reaped."""
    db = SessionLocal()
    try:
        n = len(reap_stale_runs(db))
        if settings.RUN_REAPER_RELEASES_LOCKS:
            try:
                release_abandoned_locks(db)
            except Exception:  # never let lock clean-up break the reaper
                logger.exception("run reaper: lock release failed")
                db.rollback()
        return n
    finally:
        db.close()


def reconcile_waiting_graphs(db) -> list[str]:
    """Resume LangGraph runs stuck ``waiting`` whose delegated child coding run already finished
    (the ``agent-completed`` resume callback was missed — network blip, worker crash). Purely
    DB-driven: a terminal child coding run whose ``engine_input.resume_run_id`` points at a still
    -``waiting`` parent means the parent should have resumed. Returns the resumed parent ids."""
    from ..services import langgraph_engine

    waiting = (
        db.query(AgentRun)
        .filter(AgentRun.status == "waiting", AgentRun.runtime == "langgraph")
        .all()
    )
    resumed: list[str] = []
    for parent in waiting:
        child = (
            db.query(AgentRun)
            .filter(
                AgentRun.runtime == "coding_agent",
                AgentRun.status.in_(("completed", "failed", "aborted")),
                AgentRun.engine_input["resume_run_id"].astext == str(parent.id),
            )
            .order_by(AgentRun.ended_at.desc())
            .first()
        )
        if child is None:
            continue  # its coding run is still running (or never dispatched) — leave it waiting
        try:
            langgraph_engine.resume_and_apply(
                db, parent,
                {"result": child.outcome or "", "is_error": child.status != "completed"},
            )
            db.commit()
            resumed.append(str(parent.id))
        except Exception:  # pragma: no cover - best-effort; a failed resume retries next sweep
            db.rollback()
            logger.exception("reconcile_waiting_graphs: failed to resume %s", parent.id)
    if resumed:
        logger.info("graph reconcile: resumed %d stuck waiting run(s)", len(resumed))
    return resumed


@celery.task(name="runs.reconcile_waiting_graphs")
def reconcile_waiting_graphs_task() -> int:
    """Beat entrypoint — resume graph runs whose coding delegation finished but never resumed."""
    db = SessionLocal()
    try:
        return len(reconcile_waiting_graphs(db))
    finally:
        db.close()


def reconcile_stalled_pipelines(db, *, timeout_secs: int = None) -> list[str]:
    """Crash-recovery BACKSTOP for pipeline runs (atlas #539).

    Celery's ``task_acks_late`` already redelivers a crashed ``execute_pipeline`` — and re-entry is
    now idempotent (the executor's ``_replay_action`` skips already-done nodes), so redelivery is
    safe. This sweep only catches the RESIDUAL: a run stuck ``running`` whose task message was truly
    lost (broker drop / a crash that didn't redeliver). A run is stalled iff it's ``running``, its
    ``updated_at`` is past ``timeout_secs``, AND its in-flight node has no LIVE agent run — a
    heartbeating agent run means a legitimately long node, so it's left untouched (never falsely
    re-launched regardless of the timeout). Re-launch goes through the PipelineRuntime port; the
    executor's idempotent replay then skips completed nodes. Returns the re-launched run ids."""
    from ..models.pipeline_run import PipelineRun
    from ..services import pipeline_runtime

    timeout_secs = timeout_secs if timeout_secs is not None else settings.PIPELINE_REAPER_TIMEOUT_SECS
    cutoff = func.now() - timedelta(seconds=timeout_secs)
    run_cutoff = func.now() - timedelta(seconds=settings.RUN_HEARTBEAT_TIMEOUT_SECS)
    stalled = (
        db.query(PipelineRun)
        .filter(PipelineRun.status == "running", PipelineRun.updated_at < cutoff)
        .all()
    )
    revived: list[str] = []
    for pr in stalled:
        inflight = next((s for s in (pr.node_states or []) if s.get("status") == "running"), None)
        if inflight and inflight.get("run_id"):
            alive = (
                db.query(AgentRun.id)
                .filter(
                    AgentRun.id == inflight["run_id"],
                    AgentRun.status.in_(("pending", "running")),
                    AgentRun.last_seen >= run_cutoff,
                )
                .first()
            )
            if alive:
                continue  # a legitimately long node — its agent run is still heartbeating
        pr.status = "pending"  # re-arm; execute() re-enters at cursor, idempotent replay does the rest
        revived.append(str(pr.id))
    if not revived:
        return []
    db.commit()
    rt = pipeline_runtime.resolve_pipeline_runtime()
    for pid in revived:
        try:
            rt.launch(pid)
        except Exception:  # pragma: no cover - best-effort; the next sweep retries
            logger.exception("pipeline reaper: re-launch %s failed", pid)
    logger.info("pipeline reaper: re-launched %d stalled pipeline run(s)", len(revived))
    return revived


@celery.task(name="pipelines.reconcile_stalled")
def reconcile_stalled_pipelines_task() -> int:
    """Beat entrypoint — re-launch pipeline runs stuck 'running' with no live task."""
    db = SessionLocal()
    try:
        return len(reconcile_stalled_pipelines(db))
    finally:
        db.close()
