"""Document chunking for retrieval (context supply chain, Phase 1).

Splits a document's plain-text content into small, single-topic, token-sized chunks so
the assembler can spend a token budget on the most relevant *pieces* of many documents
rather than whole sprawling pages.

Strategy: split on the markdown header hierarchy (MarkdownHeaderTextSplitter), which gives
each chunk a header-path breadcrumb ("Auth > Token Refresh > Rotation") in metadata and
keeps sections from straddling headings; then token-split any oversized section with a
RecursiveCharacterTextSplitter measured in tokens. Chunks are regenerated on every
revision write. The breadcrumb is stored in DocumentChunk.heading and feeds relevance.
"""

import logging
from typing import List, Dict, Optional

from sqlalchemy.orm import Session
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from .token_counter import count_tokens

logger = logging.getLogger(__name__)

TARGET_TOKENS = 220   # aim for chunks around this size
MAX_TOKENS = 320      # token-split any section larger than this
CHUNK_OVERLAP = 20    # token overlap between splits of one oversized section

_HEADERS_TO_SPLIT_ON = [
    ("#", "h1"),
    ("##", "h2"),
    ("###", "h3"),
    ("####", "h4"),
]

# MarkdownHeaderTextSplitter splits on structure (headers stripped into metadata);
# the recursive splitter enforces token size on oversized sections.
_header_splitter = MarkdownHeaderTextSplitter(headers_to_split_on=_HEADERS_TO_SPLIT_ON)
_size_splitter = RecursiveCharacterTextSplitter(
    chunk_size=TARGET_TOKENS,
    chunk_overlap=CHUNK_OVERLAP,
    length_function=count_tokens,
)


def _breadcrumb(meta: dict) -> Optional[str]:
    """Build a 'h1 > h2 > h3' breadcrumb from header metadata, or None if headerless."""
    parts = [meta[k] for k in ("h1", "h2", "h3", "h4") if meta.get(k)]
    return " > ".join(parts) if parts else None


def chunk_text(text: str) -> List[Dict]:
    """Split text into chunks: [{heading, content, token_count, chunk_index}].

    `heading` is the markdown header-path breadcrumb for the chunk's section (or None for
    content above any header). Sections larger than MAX_TOKENS are token-split."""
    if not text or not text.strip():
        return []

    sections = _header_splitter.split_text(text)

    out: List[Dict] = []
    for sec in sections:
        heading = _breadcrumb(getattr(sec, "metadata", None) or {})
        body = (sec.page_content or "").strip()
        if not body:
            continue
        pieces = [body] if count_tokens(body) <= MAX_TOKENS else _size_splitter.split_text(body)
        for p in pieces:
            p = p.strip()
            if p:
                out.append({"heading": heading, "content": p, "token_count": count_tokens(p)})

    for i, c in enumerate(out):
        c["chunk_index"] = i
    return out


def reindex_document(db: Session, document) -> int:
    """Regenerate the chunk set for a document from its current revision's text.

    Deletes existing chunks and recreates them. The caller is responsible for commit."""
    from ..models.document import DocumentChunk, DocumentRevision

    rev = None
    if document.current_revision_id:
        rev = db.query(DocumentRevision).filter(
            DocumentRevision.id == document.current_revision_id
        ).first()
    text = (rev.content_text if rev else "") or ""

    db.query(DocumentChunk).filter(DocumentChunk.document_id == document.id).delete()

    chunks = chunk_text(text)
    for c in chunks:
        db.add(DocumentChunk(
            document_id=document.id,
            revision_id=rev.id if rev else None,
            chunk_index=c["chunk_index"],
            heading=c["heading"],
            content=c["content"],
            token_count=c["token_count"],
        ))
    return len(chunks)


def embed_document_chunks(db: Session, document) -> int:
    """Compute pgvector embeddings for this document's chunks that don't have one yet, in ONE batched
    call (atlas #263 Phase 3). Best-effort + fail-open: no embed key / failure → leaves them NULL and
    lexical retrieval still works. Sets the caller's session dirty; the caller owns the commit.
    Returns the number of chunks embedded."""
    from ..models.document import DocumentChunk
    from . import llm_router
    from ..core.config import settings

    rows = (db.query(DocumentChunk)
            .filter(DocumentChunk.document_id == document.id, DocumentChunk.embedding.is_(None))
            .order_by(DocumentChunk.chunk_index).all())
    if not rows:
        return 0
    # Embed the heading + content (the breadcrumb sharpens the vector), batched.
    texts = [f"{r.heading}\n{r.content}" if r.heading else (r.content or "") for r in rows]
    vecs = llm_router.embed_many(texts)
    if not vecs:
        return 0
    model = getattr(settings, "DEDUP_EMBEDDING_MODEL", None)
    n = 0
    for r, v in zip(rows, vecs):
        if v is not None:
            r.embedding = v
            r.embedding_model = model
            n += 1
    return n


def embed_missing_chunks(db: Session, document_ids, cap: int = 512) -> int:
    """Batch-embed retrieval chunks lacking an embedding across the given documents, in ONE call
    (atlas #263). Self-healing safety net for context_assembly: chunks are rebuilt synchronously on
    every write, but embedded off-request (best-effort async) — so a just-edited doc's fresh chunks
    can be NULL-embedded and thus invisible to semantic search until that async pass runs (and it can
    silently fail/race/never run in prod). This lets retrieval heal on read. Bounded by ``cap`` so a
    cold corpus doesn't stall one request (the rest heal on subsequent calls). Best-effort +
    fail-open: no embed key / failure → embeddings stay NULL and lexical retrieval still works. Sets
    the caller's session dirty; the caller owns the commit. Returns the number of chunks embedded."""
    from ..models.document import DocumentChunk
    from . import llm_router
    from ..core.config import settings

    ids = list(document_ids or [])
    if not ids:
        return 0
    rows = (db.query(DocumentChunk)
            .filter(DocumentChunk.document_id.in_(ids), DocumentChunk.embedding.is_(None))
            .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index)
            .limit(cap).all())
    if not rows:
        return 0
    texts = [f"{r.heading}\n{r.content}" if r.heading else (r.content or "") for r in rows]
    vecs = llm_router.embed_many(texts)
    if not vecs:
        return 0
    model = getattr(settings, "DEDUP_EMBEDDING_MODEL", None)
    n = 0
    for r, v in zip(rows, vecs):
        if v is not None:
            r.embedding = v
            r.embedding_model = model
            n += 1
    return n


def run_embed_for_document(document_id: str) -> dict:
    """Own-session entry point (background/CLI): embed a document's chunks + commit. Never raises —
    embedding is best-effort and must not affect the request/run that triggered it."""
    from ..core.database import SessionLocal
    from ..models.document import Document

    db: Session = SessionLocal()
    try:
        document = db.query(Document).filter(Document.id == document_id).first()
        if document is None:
            return {"skipped": True, "reason": "document not found"}
        n = embed_document_chunks(db, document)
        db.commit()
        return {"embedded": n}
    except Exception:
        db.rollback()
        logger.exception("document embedding failed for %s", document_id)
        return {"skipped": True, "reason": "error"}
    finally:
        db.close()
