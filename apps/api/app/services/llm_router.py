"""LiteLLM boundary for dedup — embeddings + adjudication, provider-agnostic.

Single place the LLM provider is touched (OpenAI today; swap the model id for
Vertex/etc. later). Gated on OPENAI_API_KEY + DEDUP_ENABLED so the platform runs
without it (dedup then fails open). Tests monkeypatch ``embed`` / ``adjudicate``.
"""

from __future__ import annotations

import logging
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    return bool(settings.DEDUP_ENABLED and settings.OPENAI_API_KEY)


def embed(text: str) -> Optional[list[float]]:
    """Embed text → vector, or None when disabled/failed (caller fails open)."""
    if not is_enabled() or not (text or "").strip():
        return None
    try:
        import litellm
        resp = litellm.embedding(
            model=settings.DEDUP_EMBEDDING_MODEL, input=[text],
            api_key=settings.OPENAI_API_KEY,
        )
        return resp["data"][0]["embedding"]
    except Exception:
        logger.exception("embedding failed")
        return None


def complete(system: str, user: str, model: Optional[str] = None,
             api_key: Optional[str] = None) -> Optional[str]:
    """Generic single-shot completion → raw text, or None when no key/failed.

    ``api_key`` is the per-(workspace,stage) key resolved by the caller (epic #356); it
    falls back to the platform key only if the caller passes None. Callers gate enablement
    via ai_stage_resolver.effective_creds, so this just needs a usable key."""
    key = api_key or settings.OPENAI_API_KEY
    if not key:
        return None
    try:
        import litellm
        resp = litellm.completion(
            model=model or settings.DEDUP_ADJUDICATION_MODEL,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            api_key=key,
            temperature=0,
        )
        return resp["choices"][0]["message"]["content"]
    except Exception:
        logger.exception("LLM completion failed")
        return None


def adjudicate(system: str, user: str, model: Optional[str] = None,
               api_key: Optional[str] = None) -> Optional[str]:
    """Dedup adjudication completion (kept as a named seam for tests)."""
    return complete(system, user, model=model, api_key=api_key)
