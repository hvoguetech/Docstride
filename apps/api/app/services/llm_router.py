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
    # When the spend proxy is on it holds the provider key, so a local OPENAI_API_KEY isn't needed.
    from . import llm_proxy
    return bool(settings.DEDUP_ENABLED and (settings.OPENAI_API_KEY or llm_proxy.enabled()))


def embed(text: str) -> Optional[list[float]]:
    """Embed text → vector, or None when disabled/failed (caller fails open).

    Routes through the LiteLLM proxy when enabled (atlas #490) so embedding spend is metered;
    on a proxy error it falls back to the direct provider call."""
    if not is_enabled() or not (text or "").strip():
        return None
    from . import llm_proxy

    def _direct():
        import litellm
        return litellm.embedding(model=settings.DEDUP_EMBEDDING_MODEL, input=[text], api_key=settings.OPENAI_API_KEY)

    def _proxy():
        import litellm
        return litellm.embedding(
            model=llm_proxy.proxy_model(settings.DEDUP_EMBEDDING_MODEL), input=[text],
            api_base=settings.LLM_PROXY_URL, api_key=llm_proxy.current_key(),
            # tags must ride the request BODY (extra_body.metadata) to become request_tags in the
            # proxy ledger — the litellm `metadata=` kwarg is client-side only and isn't forwarded.
            extra_body={"metadata": llm_proxy.metadata("embeddings", llm_proxy.current_ws())},
        )
    try:
        use_proxy = llm_proxy.enabled()
        try:
            resp = _proxy() if use_proxy else _direct()
        except Exception as e:
            # fall back only when the proxy was UNREACHABLE (never on a 429 budget response)
            if use_proxy and llm_proxy.is_connection_error(e) and settings.OPENAI_API_KEY:
                logger.warning("embed proxy unreachable; falling back to the direct provider call", exc_info=True)
                resp = _direct()
            else:
                raise
        return resp["data"][0]["embedding"]
    except Exception:
        logger.exception("embedding failed")
        return None


def embed_many(texts: list[str]) -> Optional[list[Optional[list[float]]]]:
    """Batch-embed texts in ONE call → a list of vectors aligned to ``texts`` (None per empty input),
    or None when disabled/failed (caller fails open). Lets a doc's chunks embed in a single request."""
    if not is_enabled():
        return None
    idx = [i for i, t in enumerate(texts) if (t or "").strip()]
    if not idx:
        return [None] * len(texts)
    try:
        import litellm
        resp = litellm.embedding(
            model=settings.DEDUP_EMBEDDING_MODEL,
            input=[texts[i] for i in idx],
            api_key=settings.OPENAI_API_KEY,
        )
        vecs = [row["embedding"] for row in resp["data"]]
        out: list[Optional[list[float]]] = [None] * len(texts)
        for pos, i in enumerate(idx):
            out[i] = vecs[pos]
        return out
    except Exception:
        logger.exception("batch embedding failed")
        return None


def complete(system: str, user: str, model: Optional[str] = None,
             api_key: Optional[str] = None, *, stage: str = "dedup",
             workspace_slug: Optional[str] = None) -> Optional[str]:
    """Generic single-shot completion → raw text, or None when no key/failed.

    ``api_key`` is the per-(workspace,stage) key resolved by the caller (epic #356); it
    falls back to the platform key only if the caller passes None. Routes through the LiteLLM
    proxy when enabled (atlas #490) — tagged ``stage``/``workspace_slug`` — with a direct
    fallback on proxy error."""
    from . import llm_proxy
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def _direct():
        key = api_key or settings.OPENAI_API_KEY
        if not key:
            return None
        import litellm
        return litellm.completion(model=model or settings.DEDUP_ADJUDICATION_MODEL,
                                  messages=messages, api_key=key, temperature=0)

    def _proxy():
        import litellm
        return litellm.completion(
            model=llm_proxy.proxy_model(model or settings.DEDUP_ADJUDICATION_MODEL),
            messages=messages, api_base=settings.LLM_PROXY_URL, api_key=llm_proxy.current_key(),
            temperature=0,
            extra_body={"metadata": llm_proxy.metadata(stage, workspace_slug or llm_proxy.current_ws())},
        )
    try:
        use_proxy = llm_proxy.enabled()
        try:
            resp = _proxy() if use_proxy else _direct()
        except Exception as e:
            # fall back only when the proxy was UNREACHABLE (never on a 429 budget response)
            if use_proxy and llm_proxy.is_connection_error(e) and (api_key or settings.OPENAI_API_KEY):
                logger.warning("complete proxy unreachable; falling back to the direct provider call", exc_info=True)
                resp = _direct()
            else:
                raise
        return resp["choices"][0]["message"]["content"] if resp else None
    except Exception:
        logger.exception("LLM completion failed")
        return None


def complete_with_tools(system: str, user: str, tools: list, *, model: Optional[str] = None,
                        api_key: Optional[str] = None, tool_choice: str = "auto",
                        stage: str = "chat", workspace_slug: Optional[str] = None):
    """Single-shot completion WITH tools → the response ``message`` object (carries ``.content`` and
    ``.tool_calls``), or None when no key/failed. Lets the model DECIDE (tool_choice=auto) to call a
    tool — e.g. ``create_file`` when the user asks for a downloadable file — instead of, or alongside,
    a text reply. Same proxy/direct routing + tagging as ``complete``; caller falls back to ``complete``
    on None so a model without tool support never breaks normal replies."""
    from . import llm_proxy
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def _direct():
        key = api_key or settings.OPENAI_API_KEY
        if not key:
            return None
        import litellm
        return litellm.completion(model=model or settings.DEDUP_ADJUDICATION_MODEL,
                                  messages=messages, api_key=key, temperature=0,
                                  tools=tools, tool_choice=tool_choice)

    def _proxy():
        import litellm
        return litellm.completion(
            model=llm_proxy.proxy_model(model or settings.DEDUP_ADJUDICATION_MODEL),
            messages=messages, api_base=settings.LLM_PROXY_URL, api_key=llm_proxy.current_key(),
            temperature=0, tools=tools, tool_choice=tool_choice,
            extra_body={"metadata": llm_proxy.metadata(stage, workspace_slug or llm_proxy.current_ws())},
        )
    try:
        use_proxy = llm_proxy.enabled()
        try:
            resp = _proxy() if use_proxy else _direct()
        except Exception as e:
            if use_proxy and llm_proxy.is_connection_error(e) and (api_key or settings.OPENAI_API_KEY):
                logger.warning("complete_with_tools proxy unreachable; falling back to direct", exc_info=True)
                resp = _direct()
            else:
                raise
        return resp["choices"][0]["message"] if resp else None
    except Exception:
        logger.exception("LLM tool completion failed")
        return None


def adjudicate(system: str, user: str, model: Optional[str] = None,
               api_key: Optional[str] = None) -> Optional[str]:
    """Dedup adjudication completion (kept as a named seam for tests)."""
    return complete(system, user, model=model, api_key=api_key)
