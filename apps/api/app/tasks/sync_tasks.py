"""Celery tasks for outbound external-tracker sync (atlas → Linear/Jira). P2 #415.

``acks_late`` + ``autoretry_for=SyncTransientError`` + exponential backoff give at-least-once
delivery for transient remote failures (API down, rate-limited); the engine's ``sync_hash``
idempotency makes redelivery safe. Permanent conditions (repo unmapped, no token) return
early in the engine and are NOT retried.
"""

import logging

from ..celery_app import celery
from ..core.database import SessionLocal
from ..services.sync import engine
from ..services.sync.provider import SyncTransientError

logger = logging.getLogger(__name__)

_RETRY = dict(bind=True, acks_late=True, autoretry_for=(SyncTransientError,),
              retry_backoff=True, retry_backoff_max=600, max_retries=5)


@celery.task(name="sync.push_issue", **_RETRY)
def push_issue_task(self, issue_id):
    db = SessionLocal()
    try:
        engine.push_issue(db, issue_id)
    finally:
        db.close()


@celery.task(name="sync.push_comment", **_RETRY)
def push_comment_task(self, comment_id):
    db = SessionLocal()
    try:
        engine.push_comment(db, comment_id)
    finally:
        db.close()


@celery.task(name="sync.apply_inbound", **_RETRY)
def apply_inbound_task(self, provider, payload):
    from ..services.sync import inbound
    db = SessionLocal()
    try:
        inbound.apply_inbound(db, provider, payload)
    finally:
        db.close()
