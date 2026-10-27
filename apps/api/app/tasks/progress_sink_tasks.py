"""Celery task: deliver one agent journal event to one progress sink (services/progress_sinks.py).
Retries with backoff; the final failure is left on the sink as last_error."""

import logging

from ..celery_app import celery
from ..core.database import SessionLocal

logger = logging.getLogger(__name__)


@celery.task(name="progress.deliver_event", bind=True, max_retries=4, default_retry_delay=15)
def deliver_progress_event(self, sink_id: str, payload: dict):
    from ..models.progress_sink import ProgressSink
    from ..services.progress_sinks import SinkError, deliver
    db = SessionLocal()
    try:
        sink = db.query(ProgressSink).filter(ProgressSink.id == sink_id).first()
        if sink is None or not sink.enabled:
            return {"skipped": "sink missing or disabled"}
        try:
            deliver(db, sink, payload)
        except SinkError as e:
            logger.info("progress sink %s delivery failed (attempt %s): %s", sink_id, self.request.retries + 1, e)
            raise self.retry(exc=e, countdown=15 * (2 ** self.request.retries))
        return {"delivered": payload.get("id")}
    finally:
        db.close()
