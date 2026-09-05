"""Celery tasks for external-tracker sync (atlas #412).

Outbound pushes run async off the issue-mutation event (so a slow/erroring tracker never
blocks or breaks the atlas request). Inbound webhook application is DB-only and normally
runs inline in the webhook route, but is exposed here too so a route can offload it.
"""

from __future__ import annotations

import logging

from ..celery_app import celery
from ..core.database import SessionLocal
from ..services.sync import engine

logger = logging.getLogger(__name__)


@celery.task(name="sync.push_issue", bind=True, max_retries=3, default_retry_delay=20)
def push_issue_task(self, issue_id: str, provider: str = "linear"):
    """Outbound: reflect an atlas issue onto its external counterpart. Idempotent + cheap
    when there's no mapping (fast skip), so it's safe to enqueue on every issue event."""
    db = SessionLocal()
    try:
        result = engine.push_issue(db, issue_id, provider)
        if result.get("status") not in ("skipped", "unchanged"):
            logger.info("sync.push_issue %s → %s", issue_id, result)
        return result
    except Exception as exc:  # network / provider errors → retry with backoff
        logger.warning("sync.push_issue failed for %s: %s", issue_id, exc)
        raise self.retry(exc=exc)
    finally:
        db.close()
