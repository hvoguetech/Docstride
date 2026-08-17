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
def reindex_workspace_task(self, workspace_id: str | None = None, repository_id: str | None = None,
                           with_terms: bool = False, force: bool = False):
    # Enabled when a target is configured — the Atlas-owned graph-svc (GRAPH_SVC_URL, intended path) OR
    # the legacy Semantica service (SEMANTICA_URL). Checking only SEMANTICA_URL silently disabled every
    # event-driven reindex on a graph-svc-only config → the graph went stale (atlas #632 follow-up).
    # with_terms/force: events call structural-only + debounced (cheap); a manual "Reindex now" button
    # passes with_terms=True + force=True for a full, non-debounced pass (atlas #635).
    if not settings.SEMANTICA_INGEST_ENABLED or not (settings.GRAPH_SVC_URL or settings.SEMANTICA_URL):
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
        if not force and not _debounce_acquire(wid):
            return {"status": "debounced", "workspace_id": wid}

        from ..services import semantica_ingest
        res = semantica_ingest.reindex_workspace(db, wid, with_terms=with_terms)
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


@celery.task(name="semantica.reindex_entity", bind=True, max_retries=1, default_retry_delay=30)
def reindex_entity_task(self, kind: str | None = None, entity_id: str | None = None,
                        workspace_id: str | None = None, repository_id: str | None = None):
    """Entity-grain incremental refresh (atlas #631): reindex just the changed entity's subtree/
    neighborhood via graph-svc /upsert (falls back to a full-workspace reindex when incremental is off
    or the target has no /upsert). Per-entity debounce coalesces rapid re-edits of the same entity."""
    if not settings.SEMANTICA_INGEST_ENABLED or not (settings.GRAPH_SVC_URL or settings.SEMANTICA_URL):
        return {"status": "disabled"}
    if not (kind and entity_id):
        return {"status": "no_entity"}
    db = SessionLocal()
    try:
        wid = workspace_id
        if not wid and repository_id:
            wid = db.execute(text("select workspace_id from repositories where id = :r"),
                             {"r": repository_id}).scalar()
        if not wid:
            return {"status": "no_workspace"}
        wid = str(wid)
        if not _debounce_acquire(f"{wid}:{kind}:{entity_id}"):
            return {"status": "debounced", "workspace_id": wid, "kind": kind, "entity_id": entity_id}
        from ..services import semantica_ingest
        res = semantica_ingest.reindex_entity(db, wid, kind, str(entity_id))
        if res.get("status") == "pushed":
            _mark_fresh(wid)
        return {"status": res.get("status"), "workspace_id": wid, "kind": kind,
                "entity_id": str(entity_id), "graph_svc": res.get("graph_svc"),
                "fallback": res.get("fallback")}
    except Exception as exc:  # best-effort; a refresh failure must never wedge the worker
        logger.warning("semantica entity reindex failed ws=%s %s=%s: %s",
                       workspace_id, kind, entity_id, exc)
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


def get_freshness(workspace_id: str, now: int | None = None) -> dict:
    """Freshness/staleness for one workspace (atlas #631). status: 'ok' | 'stale' | 'never' | 'unknown'
    (unknown = Redis unavailable). Reads the `sem:last_reindex:<ws>` signal set on every reindex."""
    import time
    wid = str(workspace_id)
    slo = int(settings.SEMANTICA_FRESHNESS_SLO_SECS)
    now = int(now if now is not None else time.time())
    out = {"workspace_id": wid, "last_reindex": None, "staleness_secs": None,
           "slo_secs": slo, "breached": False, "status": "never"}
    try:
        import redis
        r = redis.Redis.from_url(settings.REDIS_URL, socket_timeout=2)
        raw = r.get(f"sem:last_reindex:{wid}")
    except Exception:
        out["status"] = "unknown"
        return out
    if not raw:
        out["breached"] = True          # never refreshed = stale by definition
        return out
    last = int(raw)
    stale = max(0, now - last)
    out.update(last_reindex=last, staleness_secs=stale,
               breached=stale > slo, status="stale" if stale > slo else "ok")
    return out


@celery.task(name="semantica.check_freshness", bind=True, max_retries=0)
def check_freshness_task(self):
    """Freshness SLO sweep (atlas #631): compute staleness for every non-empty workspace, emit an
    alertable WARNING per breach (the exported staleness metric), and return a summary. Runs on the beat."""
    if not settings.SEMANTICA_INGEST_ENABLED:
        return {"status": "disabled"}
    import time
    now = int(time.time())
    db = SessionLocal()
    checked = 0
    breaches = []
    try:
        rows = db.execute(text(
            "select w.id from workspaces w where exists "
            "(select 1 from repositories r where r.workspace_id = w.id) "
            "or exists (select 1 from documents d where d.workspace_id = w.id)")).fetchall()
        for (wid,) in rows:
            checked += 1
            f = get_freshness(str(wid), now=now)
            if f["breached"]:
                breaches.append(f)
                logger.warning(
                    "semantica.freshness.breach workspace=%s status=%s staleness_secs=%s slo_secs=%s",
                    f["workspace_id"], f["status"], f["staleness_secs"], f["slo_secs"])
        if breaches:
            worst = max((b["staleness_secs"] or 0) for b in breaches)
            logger.warning("semantica.freshness.summary checked=%s breached=%s worst_staleness_secs=%s",
                           checked, len(breaches), worst)
        return {"status": "done", "checked": checked, "breached": len(breaches)}
    finally:
        db.close()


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
