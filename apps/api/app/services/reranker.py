"""Cross-encoder reranking for retrieval precision (atlas #263).

A bi-encoder (embedding cosine, as in context_assembly) is fast but coarse: it scores query and
document independently, so loosely-related chunks that share vocabulary still rank high. A
cross-encoder rerank of the top-K candidates re-scores each (query, document) pair jointly and is the
single biggest lever on /ask relevance.

Provider-agnostic via LiteLLM's rerank API (Cohere / Jina / Voyage — pick by RERANK_MODEL + a
matching RERANK_API_KEY). Gated on RERANK_ENABLED + a key; FAIL-OPEN: no key / any error → returns
None so the caller keeps its existing (bi-encoder + lexical) ordering. Tests monkeypatch ``rerank``.
"""

from __future__ import annotations

import logging
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    return bool(settings.RERANK_ENABLED and settings.RERANK_API_KEY)


def rerank(query: str, documents: list[str], *, top_n: Optional[int] = None) -> Optional[list[tuple[int, float]]]:
    """Rerank ``documents`` against ``query`` with a cross-encoder.

    Returns ``[(original_index, relevance_score), ...]`` sorted by score descending (length ≤
    ``top_n``), or ``None`` when disabled/failed — in which case the caller keeps its own order.
    Indices refer back into the input ``documents`` list so the caller can map results to its items."""
    if not is_enabled() or not (query or "").strip():
        return None
    docs = [d for d in documents if (d or "").strip()]
    if not docs or len(docs) != len(documents):
        # Keep index alignment simple: only rerank when every candidate is non-empty. A candidate
        # set with blanks is unusual; falling back to input order is safe.
        if not docs:
            return None
    try:
        import litellm
        resp = litellm.rerank(
            model=settings.RERANK_MODEL,
            query=query,
            documents=documents,
            top_n=top_n or len(documents),
            api_key=settings.RERANK_API_KEY,
        )
        results = resp["results"] if isinstance(resp, dict) else getattr(resp, "results", None)
        if not results:
            return None
        out: list[tuple[int, float]] = []
        for r in results:
            idx = r["index"] if isinstance(r, dict) else getattr(r, "index", None)
            score = (r.get("relevance_score") if isinstance(r, dict)
                     else getattr(r, "relevance_score", None))
            if idx is None or score is None:
                continue
            out.append((int(idx), float(score)))
        return out or None
    except Exception:
        logger.exception("rerank failed; falling back to input order")
        return None
