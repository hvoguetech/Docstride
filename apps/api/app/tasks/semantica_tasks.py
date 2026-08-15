"""Async, debounced Semantica reindex — keep the graph fresh on change (atlas #622).

Triggered off the request path by event-bus handlers (see api/semantica.py). Structural-only on events
(fast); full content/term extraction runs via the periodic worker. Per-workspace debounce (Redis lock)
coalesces bursts so a flurry of edits = at most one reindex per window. Gated by SEMANTICA_INGEST_ENABLED.
"""
from __future__ import annotations

import logging

from sqlalchemy import text

from ..celery_app import celery
from ..core.config import settings
from ..core.database import SessionLocal

logger = logging.getLogger(__name__)

_DEBOUNCE_SECONDS = 120  # at most one reindex per workspace per window


def _debounce_acquire(workspace_id: str) -> bool:
    """True if this caller should reindex now; False if one ran within the window. Fail-open (True)
    when Redis is unavailable so we don't silently stop refreshing."""
    try:
        import redis
        r = redis.Redis.from_url(settings.REDIS_URL, socket_timeout=2)
        return bool(r.set(f"sem:reindex:{workspace_id}", "1", nx=True, ex=_DEBOUNCE_SECONDS))
    except Exception:
        return True


@celery.task(name="semantica.reindex_workspace", bind=True, max_retries=1, default_retry_delay=30)
def reindex_workspace_task(self, workspace_id: str | None = None, repository_id: str | None = None):
    if not settings.SEMANTICA_INGEST_ENABLED or not settings.SEMANTICA_URL:
        return {"status": "disabled"}
    db = SessionLocal()
    try:
        wid = workspace_id
        if not wid and repository_id:
            wid = db.execute(text("select workspace_id from repositories where id = :r"),
                             {"r": repository_id}).scalar()
        if not wid:
            return {"status": "no_workspace"}
        wid = str(wid)
        if not _debounce_acquire(wid):
            return {"status": "debounced", "workspace_id": wid}

        from ..services import semantica_ingest
        # Structural-only on events (cheap); the periodic reconcile does the LLM term pass.
        res = semantica_ingest.reindex_workspace(db, wid, with_terms=False)
        if res.get("status") == "pushed":
            _mark_fresh(wid)
        return {"status": res.get("status"), "workspace_id": wid,
                "namespace": res.get("namespace"), "nodes": res.get("nodes")}
    except Exception as exc:  # best-effort; a refresh failure must never wedge the worker
        logger.warning("semantica reindex task failed for ws=%s repo=%s: %s",
                       workspace_id, repository_id, exc)
        return {"status": "error", "error": str(exc)}
    finally:
        db.close()


def _mark_fresh(workspace_id: str) -> None:
    """Record last-successful-reindex time (freshness/staleness signal, #628). Fail-safe."""
    try:
        import time
        import redis
        r = redis.Redis.from_url(settings.REDIS_URL, socket_timeout=2)
        r.set(f"sem:last_reindex:{workspace_id}", int(time.time()))
    except Exception:
        pass


@celery.task(name="semantica.reconcile_all", bind=True, max_retries=0)
def reconcile_all_workspaces(self):
    """Freshness backstop (#628): full reindex (incl. LLM terms) of every non-empty workspace. Runs on
    the beat schedule; refreshes terms + catches anything the event-driven structural refresh missed."""
    if not settings.SEMANTICA_INGEST_ENABLED or not (settings.GRAPH_SVC_URL or settings.SEMANTICA_URL):
        return {"status": "disabled"}
    db = SessionLocal()
    done = 0
    try:
        from ..services import semantica_ingest
        rows = db.execute(text(
            "select w.id from workspaces w where exists "
            "(select 1 from repositories r where r.workspace_id = w.id) "
            "or exists (select 1 from documents d where d.workspace_id = w.id)")).fetchall()
        for (wid,) in rows:
            wid = str(wid)
            try:
                res = semantica_ingest.reindex_workspace(db, wid, with_terms=True)
                if res.get("status") == "pushed":
                    _mark_fresh(wid); done += 1
            except Exception as exc:
                logger.warning("reconcile failed for ws=%s: %s", wid, exc)
        return {"status": "done", "reconciled": done}
    finally:
        db.close()
