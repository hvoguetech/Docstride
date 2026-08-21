"""Async document parsing (atlas #649) — normalize an uploaded file to markdown OFF the request path.

The upload endpoint stores the original + creates the Document in a ``parsing`` state and enqueues
:func:`parse_document_task`; the worker fetches the original from object_store, runs it through
``doc_import.parse_to_markdown`` (which routes to the Docling parse-svc with a local fallback, atlas #648),
writes the markdown into the document's revision, reindexes retrieval chunks, and flips
``source_file.status`` to ``ready`` (or ``failed`` + error). The core is :func:`_parse_document` (plain,
session-injected) so it's unit-testable without a broker.
"""

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..celery_app import celery
from ..core.database import SessionLocal

logger = logging.getLogger(__name__)


def _parse_document(db: Session, document_id: str) -> dict:
    """Parse the stored original for ``document_id`` into markdown and publish it into the doc's current
    revision. Idempotent-ish (re-running re-parses). Returns a small status dict; marks source_file
    ``failed`` (never raises) when the file is unreadable so the UI can show a clear error."""
    from ..models.document import Document
    from ..services import doc_import
    from ..services.object_store import blob_store

    doc = db.query(Document).filter(Document.id == document_id).first()
    if doc is None:
        return {"status": "missing", "document_id": document_id}
    sf = dict(doc.source_file or {})
    key = sf.get("blob_key")
    if not key:
        return {"status": "no_source", "document_id": document_id}

    def _finish(**changes):
        merged = {**sf, **changes}
        doc.source_file = merged            # reassign so SQLAlchemy flags the JSONB dirty
        db.commit()
        return {"status": merged.get("status"), "document_id": document_id}

    try:
        content = blob_store.get_bytes(key)
    except Exception as e:
        logger.exception("doc parse: blob fetch failed for %s", document_id)
        return _finish(status="failed", error=f"could not read the stored file: {e}")

    try:
        title, markdown = doc_import.parse_to_markdown(sf.get("name") or "upload", content, sf.get("mime"))
    except doc_import.DocImportError as e:
        return _finish(status="failed", error=str(e))
    except Exception as e:  # pragma: no cover — unexpected parser failure
        logger.exception("doc parse: unexpected failure for %s", document_id)
        return _finish(status="failed", error=f"parse failed: {e}")

    # Publish the markdown into the document's current revision (nobody has seen the placeholder yet).
    rev = None
    if doc.current_revision_id:
        from ..models.document import DocumentRevision
        rev = db.query(DocumentRevision).filter(DocumentRevision.id == doc.current_revision_id).first()
    if rev is not None:
        rev.title = title or rev.title
        rev.content_text = markdown
        rev.content_json = {"type": "doc", "format": "markdown", "source": markdown}
        rev.content_html = ""
    if title:
        doc.title = title

    result = _finish(status="ready", parsed_at=datetime.now(timezone.utc).isoformat(),
                     chars=len(markdown), error=None)

    # Rebuild retrieval chunks + embeddings from the freshly-parsed content (best-effort).
    try:
        from ..services import chunking
        chunking.reindex_document(db, doc)
        db.commit()
        chunking.run_embed_for_document(str(doc.id))
    except Exception:  # pragma: no cover
        logger.debug("doc parse: chunk reindex/embed failed for %s", document_id, exc_info=True)
    return result


@celery.task(name="docs.parse_document", bind=True, max_retries=2, default_retry_delay=15)
def parse_document_task(self, document_id: str):
    """Worker entry: parse the uploaded original into markdown (atlas #649)."""
    db = SessionLocal()
    try:
        return _parse_document(db, document_id)
    finally:
        db.close()
