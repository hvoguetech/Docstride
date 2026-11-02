"""In-process event bus for automation triggers — with a durable record (agent-readiness M4.1).

Every emitted event is written to ``event_outbox`` together with how each handler fared. A handler
that raises is no longer just printed and forgotten: the worker retries the failed handlers (only
those) with backoff — see ``services/event_outbox.retry_due``. Recording is best-effort: if the
database is unavailable the event is still dispatched in-process exactly as before.

Payloads carry ``actor.user_type`` (human | agent) when an actor id is present, so downstream
consumers (automations, command triggers) can tell agent-made events apart and avoid loops.
"""

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5


def handler_name(handler: Callable) -> str:
    return f"{getattr(handler, '__module__', '?')}.{getattr(handler, '__qualname__', repr(handler))}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def next_attempt(attempts: int) -> datetime:
    """Backoff: 1, 2, 4, 8 … minutes after the latest attempt."""
    return _now() + timedelta(minutes=2 ** max(0, attempts - 1))


class EventBus:
    """Simple in-process event bus for dispatching automation events."""

    def __init__(self):
        self._handlers: Dict[str, List[Callable]] = {}
        # Session factory for the outbox record (SessionLocal by default; tests point it at theirs).
        self.session_factory: Optional[Callable] = None
        self.record_events: bool = True

    def on(self, event_type: str, handler: Callable):
        """Register a handler for an event type. Registering the same handler for the same event
        again is a no-op — modules that both wire the automation engine must not make rules fire
        twice."""
        handlers = self._handlers.setdefault(event_type, [])
        if handler not in handlers:
            handlers.append(handler)

    def off(self, event_type: str, handler: Callable):
        """Unregister a handler for an event type."""
        if event_type in self._handlers:
            self._handlers[event_type] = [
                h for h in self._handlers[event_type] if h != handler
            ]

    def handlers_for(self, event_type: str) -> List[Callable]:
        return list(self._handlers.get(event_type, []))

    async def emit(self, event_type: str, data: dict):
        """Emit an event to all registered handlers, recording the event and each handler's result."""
        handlers = self._handlers.get(event_type, [])
        db = self._session()
        row = None
        try:
            if db is not None:
                _enrich_actor(db, data)
                row = self._record(db, event_type, data)
            results = await self.run_handlers(event_type, data, handlers)
            if row is not None:
                self._finish(db, row, results, attempted=True)
        finally:
            if db is not None:
                try:
                    db.close()
                except Exception:
                    pass

    async def run_handlers(self, event_type: str, data: dict, handlers: List[Callable]) -> Dict[str, str]:
        results: Dict[str, str] = {}
        for handler in handlers:
            name = handler_name(handler)
            try:
                if asyncio.iscoroutinefunction(handler):
                    await handler(event_type, data)
                else:
                    handler(event_type, data)
                results[name] = "ok"
            except Exception as e:
                logger.warning("event handler %s failed for %s: %s", name, event_type, e)
                results[name] = f"error: {str(e)[:500]}"
        return results

    # ── durable record ────────────────────────────────────────────────────────────

    def _session(self):
        if not self.record_events:
            return None
        try:
            if self.session_factory is None:
                from ..core.database import SessionLocal
                return SessionLocal()
            return self.session_factory()
        except Exception:  # pragma: no cover - never block dispatch
            return None

    def _record(self, db, event_type: str, data: dict):
        try:
            from ..models.orchestration import EventOutbox
            actor = (data or {}).get("actor") or {}
            row = EventOutbox(event_type=event_type, payload=json.loads(json.dumps(data or {}, default=str)),
                              actor_id=_uuid_or_none(actor.get("id")), actor_type=actor.get("user_type"),
                              status="pending", handlers={})
            db.add(row)
            db.commit()
            return row
        except Exception:
            logger.debug("event_outbox record skipped for %s", event_type, exc_info=True)
            try:
                db.rollback()
            except Exception:
                pass
            return None

    def _finish(self, db, row, results: Dict[str, str], *, attempted: bool) -> None:
        try:
            merged = dict(row.handlers or {})
            merged.update(results)
            row.handlers = merged
            failed = {k: v for k, v in merged.items() if v != "ok"}
            if attempted:
                row.attempts = (row.attempts or 0) + 1
            if not failed:
                row.status, row.delivered_at, row.next_attempt_at, row.last_error = "delivered", _now(), None, None
            elif row.attempts >= MAX_ATTEMPTS:
                row.status, row.next_attempt_at = "failed", None
                row.last_error = "; ".join(f"{k}: {v}" for k, v in failed.items())[:2000]
            else:
                row.status, row.next_attempt_at = "pending", next_attempt(row.attempts)
                row.last_error = "; ".join(f"{k}: {v}" for k, v in failed.items())[:2000]
            db.commit()
        except Exception:
            logger.debug("event_outbox finish skipped", exc_info=True)
            try:
                db.rollback()
            except Exception:
                pass


def _uuid_or_none(v):
    import uuid
    try:
        return uuid.UUID(str(v)) if v else None
    except (TypeError, ValueError):
        return None


def _enrich_actor(db, data: Any) -> None:
    """Add ``actor.user_type`` when the payload names an actor id but not its type."""
    if not isinstance(data, dict):
        return
    actor = data.get("actor")
    if not isinstance(actor, dict) or actor.get("user_type") or not actor.get("id"):
        return
    try:
        from ..core.actors import is_agent_account
        from ..models.user import User
        uid = _uuid_or_none(actor.get("id"))
        u = db.get(User, uid) if uid else None
        if u is not None:
            actor["user_type"] = "agent" if is_agent_account(u) else "human"
    except Exception:  # pragma: no cover - enrichment is best-effort
        pass


# Global singleton instance
event_bus = EventBus()
