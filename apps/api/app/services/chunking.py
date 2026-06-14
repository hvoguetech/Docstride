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

from typing import List, Dict, Optional

from sqlalchemy.orm import Session
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from .token_counter import count_tokens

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
