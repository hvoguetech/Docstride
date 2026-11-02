"""Beat tasks for agent orchestration (docs/agent-readiness-plan.md, M4): retry failed event handlers,
run due command schedules, and prune old event / idempotency records."""

import logging

from ..celery_app import celery
from ..core.database import SessionLocal

logger = logging.getLogger(__name__)


@celery.task(name="events.retry_outbox")
def retry_outbox_task() -> dict:
    from ..services import event_outbox
    db = SessionLocal()
    try:
        return event_outbox.retry_due(db)
    finally:
        db.close()


@celery.task(name="commands.run_schedules")
def run_schedules_task() -> int:
    from ..services import command_dispatch
    db = SessionLocal()
    try:
        return command_dispatch.run_due_schedules(db)
    finally:
        db.close()


@celery.task(name="orchestration.prune")
def prune_task() -> dict:
    from ..services import event_outbox, idempotency
    db = SessionLocal()
    try:
        return {"events": event_outbox.prune(db), "idempotency_keys": idempotency.prune(db)}
    finally:
        db.close()


@celery.task(name="agents.daily_digest")
def agent_digest_task() -> int:
    import asyncio
    from ..services import agent_digest
    db = SessionLocal()
    try:
        return asyncio.run(agent_digest.send_all(db))
    finally:
        db.close()
