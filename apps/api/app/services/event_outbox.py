"""Retry failed event handlers from the durable event log (agent-readiness M4.1).

``event_bus.emit`` records each event in ``event_outbox`` with every handler's result. This module
re-runs, for due events, ONLY the handlers that failed (never re-running ones that succeeded), with
exponential backoff, until they succeed or ``MAX_ATTEMPTS`` is reached (then the event is ``failed``
and shows up in ``recent_failures`` for an operator).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from ..models.orchestration import EventOutbox
from .event_bus import event_bus, handler_name

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# Modules that register event_bus handlers at import. The worker doesn't import the API routers, so
# load them before retrying — otherwise a failed handler would look "no longer registered".
HANDLER_MODULES = ("app.api.issues", "app.api.automations", "app.api.sync", "app.api.semantica",
                   "app.services.command_dispatch")


def ensure_handlers_loaded() -> None:
    import importlib
    for m in HANDLER_MODULES:
        try:
            importlib.import_module(m)
        except Exception:  # pragma: no cover - a broken optional module mustn't stop the others
            logger.warning("event_outbox: couldn't load handler module %s", m, exc_info=True)


def retry_due(db: Session, limit: int = 100) -> dict:
    """Re-run the failed handlers of due pending events. Returns counts."""
    ensure_handlers_loaded()
    rows = (db.query(EventOutbox)
            .filter(EventOutbox.status == "pending", EventOutbox.next_attempt_at.isnot(None),
                    EventOutbox.next_attempt_at <= _now())
            .order_by(EventOutbox.next_attempt_at).limit(limit).all())
    delivered = still_failing = 0
    for row in rows:
        failed_names = {k for k, v in (row.handlers or {}).items() if v != "ok"}
        handlers = [h for h in event_bus.handlers_for(row.event_type) if handler_name(h) in failed_names]
        gone = failed_names - {handler_name(h) for h in handlers}
        results = asyncio.run(event_bus.run_handlers(row.event_type, dict(row.payload or {}), handlers)) if handlers else {}
        for name in gone:   # handler no longer registered (code changed) — nothing left to retry
            results[name] = "ok"
        event_bus._finish(db, row, results, attempted=True)
        if row.status == "delivered":
            delivered += 1
        else:
            still_failing += 1
    return {"retried": len(rows), "delivered": delivered, "still_failing": still_failing}


def recent_failures(db: Session, days: int = 7, limit: int = 50) -> list[dict]:
    rows = (db.query(EventOutbox)
            .filter(EventOutbox.status.in_(("pending", "failed")), EventOutbox.attempts > 0,
                    EventOutbox.created_at >= _now() - timedelta(days=days))
            .order_by(EventOutbox.created_at.desc()).limit(limit).all())
    return [{"id": str(r.id), "event_type": r.event_type, "status": r.status, "attempts": r.attempts,
             "last_error": r.last_error, "next_attempt_at": r.next_attempt_at.isoformat() if r.next_attempt_at else None,
             "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]


def prune(db: Session, keep_days: int = 30) -> int:
    """Delete delivered events older than ``keep_days`` (failed ones are kept for inspection)."""
    n = (db.query(EventOutbox)
         .filter(EventOutbox.status == "delivered", EventOutbox.created_at < _now() - timedelta(days=keep_days))
         .delete(synchronize_session=False))
    db.commit()
    return n
