"""Spec sync (atlas #259) — keep the spec Document current from the live interactive build.

In the interactive/Freestyle route the spec is a *living* document, not an upfront gate: as the
agent builds and the human iterates, this writes what got built back onto the spec Document as a
new revision, so traceability + memory hold even in the fast, visual loop. Agent-authored drafting
(allowed); the human gate is promote-to-PR, not this.
"""

from __future__ import annotations

import logging

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models.document import Document, DocumentRevision

logger = logging.getLogger(__name__)


def sync_spec(db: Session, document: Document, markdown: str, *, editor_id,
              summary: str = "Synced from the live build") -> DocumentRevision:
    """Write ``markdown`` as the document's new current revision (markdown-shaped content_json,
    matching the import/spec-writer convention). Reindexes best-effort. Caller commits."""
    max_rev = (db.query(func.max(DocumentRevision.revision_number))
               .filter(DocumentRevision.document_id == document.id).scalar() or 0)
    revision = DocumentRevision(
        document_id=document.id, revision_number=max_rev + 1,
        editor_id=editor_id or document.author_id, title=document.title,
        content_json={"type": "doc", "format": "markdown", "source": markdown},
        content_html="", content_text=markdown, summary=summary,
    )
    db.add(revision)
    db.flush()
    document.current_revision_id = revision.id
    try:
        from . import chunking
        chunking.reindex_document(db, document)
    except Exception:  # pragma: no cover - reindex is best-effort
        logger.debug("reindex after spec sync skipped", exc_info=True)
    return revision
