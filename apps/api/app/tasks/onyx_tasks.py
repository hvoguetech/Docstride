"""Celery tasks for indexing workspace documents/specs into Onyx KnowledgeHub.

One Onyx project (document set) per workspace, named after the workspace. These run
off the request path so document create/revision returns immediately.
"""

import logging

from ..celery_app import celery
from ..core.database import SessionLocal

logger = logging.getLogger(__name__)


@celery.task(name="onyx.index_document", bind=True, max_retries=3, default_retry_delay=20)
def onyx_index_document(self, document_id: str):
    """(Re)index a single document into its workspace's Onyx project."""
    db = SessionLocal()
    try:
        from ..services.onyx_indexing import index_one
        result = index_one(db, document_id)
        logger.info("onyx index document %s → %s", document_id, result)
        return result
    except Exception as exc:
        logger.exception("onyx index_document failed for %s", document_id)
        raise self.retry(exc=exc)
    finally:
        db.close()


@celery.task(name="onyx.ensure_workspace_project", bind=True, max_retries=3, default_retry_delay=20)
def onyx_ensure_workspace_project(self, workspace_id: str):
    """Ensure the per-workspace Onyx project (document set) exists."""
    db = SessionLocal()
    try:
        from ..models.workspace import Workspace
        from ..services import onyx
        if not onyx.is_enabled():
            return {"skipped": True, "reason": "onyx disabled"}
        ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
        if ws is None:
            return {"skipped": True, "reason": "workspace missing"}
        ok = onyx.ensure_project(onyx.workspace_project_name(ws), description=ws.description)
        return {"ensured": ok, "project": onyx.workspace_project_name(ws)}
    except Exception as exc:
        logger.exception("onyx ensure_workspace_project failed for %s", workspace_id)
        raise self.retry(exc=exc)
    finally:
        db.close()


@celery.task(name="onyx.index_workspace", bind=True, max_retries=2, default_retry_delay=30)
def onyx_index_workspace(self, workspace_id: str):
    """Backfill: ensure the project + (re)index every document in the workspace."""
    db = SessionLocal()
    try:
        from ..services.onyx_indexing import index_workspace
        result = index_workspace(db, workspace_id)
        logger.info("onyx index workspace %s → %s", workspace_id, result)
        return result
    except Exception as exc:
        logger.exception("onyx index_workspace failed for %s", workspace_id)
        raise self.retry(exc=exc)
    finally:
        db.close()
