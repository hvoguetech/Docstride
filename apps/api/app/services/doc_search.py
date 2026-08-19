"""Workspace-wide semantic search over spec content (atlas).

Embed the query and pull the nearest document chunks (pgvector cosine) across EVERY spec in the
workspace — so you can find a term, a scenario, or any content without knowing which spec it's in.
Reuses the same embedding + chunk store the /ask RAG uses, and self-heals missing embeddings first so
freshly-edited specs are findable. Fail-open: no embed key / no embedded chunks → empty results.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from ..models.document import Document, DocumentChunk

logger = logging.getLogger(__name__)

_PER_DOC_CAP = 3          # don't let one spec flood the results
_SIM_FLOOR = 0.28         # ignore weak matches (cosine similarity 0..1)


def search(db: Session, workspace, query: str, *, limit: int = 20) -> list[dict]:
    """Top matching chunks for ``query`` across the workspace's specs, best-first:
    ``[{document_id, doc_title, heading, snippet, score}]``. Empty when there's nothing to search or
    embeddings are unavailable."""
    q = (query or "").strip()
    if not q:
        return []

    doc_by_id = {d.id: d for d in
                 db.query(Document).filter(Document.workspace_id == workspace.id).all()}
    doc_ids = list(doc_by_id.keys())
    if not doc_ids:
        return []

    from . import chunking, llm_router
    # Self-heal: embed any not-yet-embedded chunks so recently-edited specs are searchable (best-effort).
    try:
        if chunking.embed_missing_chunks(db, doc_ids):
            db.commit()
    except Exception:  # pragma: no cover - embedding is best-effort; never break search
        db.rollback()

    try:
        qvec = llm_router.embed(q)
    except Exception:  # pragma: no cover
        qvec = None
    if qvec is None:
        return []

    dist = DocumentChunk.embedding.cosine_distance(qvec)
    rows = (db.query(DocumentChunk, dist)
            .filter(DocumentChunk.document_id.in_(doc_ids), DocumentChunk.embedding.isnot(None))
            .order_by(dist).limit(limit * 4).all())

    out: list[dict] = []
    per_doc: dict = {}
    for ch, d in rows:
        sim = 1.0 - float(d)
        if sim < _SIM_FLOOR:
            break  # distance-ordered → everything after is weaker too
        if per_doc.get(ch.document_id, 0) >= _PER_DOC_CAP:
            continue
        per_doc[ch.document_id] = per_doc.get(ch.document_id, 0) + 1
        doc = doc_by_id.get(ch.document_id)
        out.append({
            "document_id": str(ch.document_id),
            "doc_title": (doc.title if doc else None),
            "heading": ch.heading,
            "snippet": (ch.content or "").strip()[:400],
            "score": round(sim, 3),
        })
        if len(out) >= limit:
            break
    return out
