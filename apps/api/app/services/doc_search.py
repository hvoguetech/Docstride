"""Workspace-wide semantic search over spec content (atlas).

Embed the query and pull the nearest document chunks (pgvector cosine) across EVERY spec in the
workspace, then optionally sharpen the order with the cross-encoder reranker and synthesize a grounded,
cited answer. Reuses the /ask RAG store (self-heals missing embeddings first). Every layer is fail-open:
no embed key → empty; no rerank key → cosine order; no LLM key → results without an answer.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from ..models.document import Document, DocumentChunk

logger = logging.getLogger(__name__)

_PER_DOC_CAP = 3          # don't let one spec flood the results
_SIM_FLOOR = 0.28         # ignore weak matches (cosine similarity 0..1)


def search(db: Session, workspace, query: str, *, limit: int = 20) -> list[dict]:
    """Top matching chunks for ``query`` across the workspace's specs, best-first (cosine, then a
    cross-encoder rerank when available): ``[{document_id, doc_title, heading, snippet, score}]``.
    Empty when there's nothing to search or embeddings are unavailable."""
    q = (query or "").strip()
    if not q:
        return []

    doc_by_id = {d.id: d for d in
                 db.query(Document).filter(Document.workspace_id == workspace.id).all()}
    doc_ids = list(doc_by_id.keys())
    if not doc_ids:
        return []

    from . import chunking, llm_router, reranker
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
    # (chunk, cosine_sim) candidates above the noise floor, cosine-ordered.
    cand = [(ch, 1.0 - float(d)) for ch, d in rows if (1.0 - float(d)) >= _SIM_FLOOR]
    if not cand:
        return []

    # Cross-encoder rerank (fail-open): re-score each (query, chunk) pair jointly so loosely-related
    # chunks that merely share vocabulary drop down. None when rerank is off → keep cosine order. The
    # DISPLAYED score stays the cosine similarity (a stable 0..1); rerank only changes ordering.
    order = reranker.rerank(q, [(ch.content or "") for ch, _ in cand], top_n=limit * 3)
    if order:
        cand = [cand[i] for i, _score in order]

    out: list[dict] = []
    per_doc: dict = {}
    for ch, sim in cand:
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


def answer(db, workspace, query: str, *, top_k: int = 8, history=None) -> dict:
    """RAG over the workspace: retrieve (search + rerank), then synthesize a grounded, cited answer from
    the top hits. ``history`` (prior ``[{role, content}]`` turns) is folded in so follow-ups resolve
    ("…and refunds?") — but the answer must still come ONLY from the retrieved Material. Returns
    ``{answer, results}``. Fail-open: no hits → a plain 'not found'; no LLM key → results, no answer."""
    q = (query or "").strip()
    if not q:
        return {"answer": "", "results": []}
    hits = search(db, workspace, q, limit=top_k)
    if not hits:
        return {"answer": "No matching spec content found in this workspace.", "results": []}

    from . import ai_stage_resolver
    from .llm import call_llm
    creds = ai_stage_resolver.effective_creds(db, workspace.id, "spec_writer")
    if not creds.api_key:
        return {"answer": None, "results": hits}  # search still returns; just no synthesized answer

    material = "\n\n".join(
        f"[{h['doc_title'] or 'Untitled spec'}{(' · ' + h['heading']) if h['heading'] else ''}]\n{h['snippet']}"
        for h in hits)
    system = (
        "You answer a question about a set of product specs using ONLY the provided material (excerpts "
        "from across the workspace's specs). Be concise. Cite the specs you used inline like (Spec "
        "title). If the answer isn't in the material, say so plainly — do not invent."
    )
    # Prior turns give context for resolving the current (possibly anaphoric) question — NOT a source.
    convo = ""
    lines = []
    for turn in (history or [])[-6:]:
        if not isinstance(turn, dict):
            continue
        content = (turn.get("content") or "").strip()
        if not content:
            continue
        who = "User" if turn.get("role") == "user" else "Assistant"
        lines.append(f"{who}: {content[:800]}")
    if lines:
        convo = ("Conversation so far (context for the follow-up; do NOT treat as source material):\n"
                 + "\n".join(lines) + "\n\n")
    user = f"Material (spec excerpts):\n\n{material}\n\n---\n{convo}Question: {q}"
    try:
        ans = (call_llm(system, user, model=creds.model, api_key=creds.api_key) or "").strip()
    except Exception:  # pragma: no cover - answer is best-effort; results still stand
        ans = None
    return {"answer": ans or None, "results": hits}
