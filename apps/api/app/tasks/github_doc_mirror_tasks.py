"""Celery task: mirror a document revision to GitHub (services/github_doc_mirror.py)."""

import logging

from ..celery_app import celery
from ..core.database import SessionLocal

logger = logging.getLogger(__name__)


@celery.task(name="github.mirror_document_revision", bind=True, max_retries=3, default_retry_delay=30)
def mirror_document_revision(self, revision_id: str):
    db = SessionLocal()
    try:
        from ..services.github_doc_mirror import mirror_revision
        result = mirror_revision(db, revision_id)
        logger.info("github mirror revision %s → %s", revision_id, result)
        return result
    finally:
        db.close()
