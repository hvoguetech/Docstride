"""Thin LLM boundary for the spec-extraction agent (plan §9.4).

``call_llm`` (single-shot) and ``stream_llm`` (incremental) are the *only* places the
Anthropic client is touched. Both are imported lazily so the app (and the test suite) run
without the ``anthropic`` package installed, and both no-op (return ``None``) when no API key
is configured. Tests monkeypatch them to inject a canned response — the established
external-call idiom in this repo.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

from ..core.config import settings

logger = logging.getLogger(__name__)

# Conservative cap; extraction prompts return compact JSON.
_MAX_TOKENS = 8192

# Streaming cap. Larger than the single-shot cap because adaptive thinking shares this budget
# (thinking + the visible answer both count toward max_tokens), so leave the model headroom.
_STREAM_MAX_TOKENS = 16384


def is_enabled() -> bool:
    """True when extraction may call the model using the PLATFORM env key (master switch +
    env key present). Per-(workspace,stage) keys are gated by the caller via the resolved key
    passed to ``call_llm`` (see services/ai_stage_resolver.py)."""
    return bool(settings.SPEC_EXTRACTION_ENABLED and settings.ANTHROPIC_API_KEY)


def _route_provider(provider: Optional[str], model: Optional[str]) -> str:
    """The backend to dispatch to: explicit ``provider`` wins, else inferred from the model id,
    else Anthropic (the historical default). Non-Anthropic providers route through LiteLLM."""
    from . import ai_stages
    p = (provider or "").lower() or ai_stages.provider_from_model_id(model) or "anthropic"
    return p


def _litellm_kwargs(mdl: str, *, api_key: Optional[str], stage: Optional[str],
                    workspace_slug: Optional[str]) -> Optional[dict]:
    """Base ``litellm.completion`` kwargs for a non-Anthropic call, or None when no key is available.

    A RESOLVED key (a workspace BYO or admin key) is used DIRECTLY: the LiteLLM spend proxy holds only
    platform *virtual* keys, so it can't dispatch a workspace's own Google/OpenRouter/OpenAI key. Only
    when there's no explicit key do we route through the proxy (the platform-key path, which meters
    spend). This is what makes BYO keys work whether or not the proxy is enabled."""
    from . import llm_proxy
    if api_key:
        return {"model": mdl, "api_key": api_key}
    if llm_proxy.enabled():
        return {"model": llm_proxy.proxy_model(mdl), "api_base": settings.LLM_PROXY_URL,
                "api_key": llm_proxy.current_key(),
                "extra_body": {"metadata": llm_proxy.metadata(stage or "chat",
                                                              workspace_slug or llm_proxy.current_ws())}}
    return None


def _complete_litellm(system: str, user: str, *, provider: str, model: Optional[str],
                      api_key: Optional[str], stage: Optional[str], workspace_slug: Optional[str],
                      max_tokens: Optional[int] = None) -> Optional[str]:
    """Single-shot completion for a non-Anthropic provider via LiteLLM — raw text, or None on failure."""
    from . import ai_stages
    mdl = ai_stages.normalize_model_id(provider, model)
    base = _litellm_kwargs(mdl, api_key=api_key, stage=stage, workspace_slug=workspace_slug) if mdl else None
    if base is None:
        logger.info("call_llm(litellm) skipped: no model/key for provider=%s", provider)
        return None
    try:
        import litellm
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        resp = litellm.completion(**base, messages=messages, temperature=0, max_tokens=max_tokens or _MAX_TOKENS)
        return resp["choices"][0]["message"]["content"]
    except Exception:
        logger.exception("call_llm(litellm) failed for provider=%s", provider)
        return None


def _stream_litellm(
    system: str, user: str, *, provider: str, model: Optional[str], api_key: Optional[str],
    on_delta: Optional[Callable[[str, str], None]], stage: Optional[str], workspace_slug: Optional[str],
) -> Optional[str]:
    """Streaming completion for a non-Anthropic provider via LiteLLM (google/openai/openrouter).

    Mirrors :func:`stream_llm`'s contract — emits ``on_delta("text", …)`` fragments and returns the
    full answer, or None on failure. No thinking deltas (Anthropic-only feature)."""
    from . import ai_stages
    mdl = ai_stages.normalize_model_id(provider, model)
    base = _litellm_kwargs(mdl, api_key=api_key, stage=stage, workspace_slug=workspace_slug) if mdl else None
    if base is None:
        logger.info("stream_llm(litellm) skipped: no model/key for provider=%s", provider)
        return None
    try:
        import litellm
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        parts: list[str] = []
        for chunk in litellm.completion(**base, messages=messages, stream=True):
            try:
                piece = chunk["choices"][0]["delta"].get("content")
            except (KeyError, IndexError, AttributeError, TypeError):
                piece = None
            if piece:
                parts.append(piece)
                if on_delta:
                    on_delta("text", piece)
        return "".join(parts)
    except Exception:
        logger.exception("stream_llm(litellm) failed for provider=%s", provider)
        return None


def call_llm(
    system: str, user: str, *, model: Optional[str] = None, api_key: Optional[str] = None,
    stage: Optional[str] = None, workspace_slug: Optional[str] = None,
    provider: Optional[str] = None, max_tokens: Optional[int] = None,
) -> Optional[str]:
    """Single-shot completion. Returns the model's text, or None when disabled/failed.

    ``api_key`` is the resolved key for this call (a workspace's BYO key when set);
    falls back to the platform env key. The master switch (SPEC_EXTRACTION_ENABLED) still
    applies. Kept synchronous so callers can run it inside ``asyncio.to_thread``.

    ``provider`` selects the backend (else inferred from the model id, else Anthropic). Anthropic
    uses the native SDK below; google/openai/openrouter route through LiteLLM (:func:`_complete_litellm`),
    calling the resolved key directly so a workspace's BYO key works regardless of the proxy.

    When the LiteLLM proxy is enabled (atlas #490) the Anthropic path routes through it (which holds the
    provider key + meters spend) instead of straight to Anthropic; ``stage``/``workspace_slug``
    tag the spend row. On any proxy error it falls back to the direct provider call.
    """
    prov = _route_provider(provider, model)
    if prov != "anthropic":
        if not settings.SPEC_EXTRACTION_ENABLED:
            logger.info("LLM call skipped: extraction disabled")
            return None
        return _complete_litellm(system, user, provider=prov, model=model, api_key=api_key,
                                 stage=stage, workspace_slug=workspace_slug, max_tokens=max_tokens)

    key = api_key or settings.ANTHROPIC_API_KEY
    if not (settings.SPEC_EXTRACTION_ENABLED and key):
        logger.info("LLM call skipped: no Anthropic key (workspace or env) or extraction disabled")
        return None

    try:
        import anthropic  # lazy: only needed when a key is configured
    except ImportError:
        logger.warning("anthropic package not installed; spec extraction disabled")
        return None

    from . import llm_proxy
    mdl = model or settings.SPEC_EXTRACTION_MODEL

    def _do(use_proxy: bool) -> Optional[str]:
        if use_proxy:
            client = anthropic.Anthropic(api_key=llm_proxy.current_key(), base_url=llm_proxy.anthropic_base_url())
            extra = llm_proxy.tags_header(stage, workspace_slug or llm_proxy.current_ws()) or None
        else:
            client = anthropic.Anthropic(api_key=key)
            extra = None
        resp = client.messages.create(
            model=mdl, max_tokens=(max_tokens or _MAX_TOKENS), system=system,
            messages=[{"role": "user", "content": user}], extra_headers=extra,
        )
        parts = [block.text for block in resp.content if getattr(block, "type", None) == "text"]
        return "".join(parts) if parts else None

    use_proxy = llm_proxy.enabled()
    try:
        return _do(use_proxy)
    except Exception as e:  # network / API errors must never crash the request that triggered us
        # Fall back to the direct call ONLY if the proxy was unreachable — a proxy HTTP error
        # (e.g. 429 budget-exceeded) must NOT bypass to the provider, or the cap is meaningless.
        if use_proxy and llm_proxy.is_connection_error(e):
            logger.warning("call_llm proxy unreachable; falling back to the direct provider call", exc_info=True)
            try:
                return _do(False)
            except Exception:
                logger.exception("call_llm failed (direct fallback)")
                return None
        logger.exception("LLM call failed during spec extraction")
        return None


def call_llm_document(
    system: str, user: str, *, document: bytes, media_type: str = "application/pdf",
    model: Optional[str] = None, api_key: Optional[str] = None,
    stage: Optional[str] = None, workspace_slug: Optional[str] = None,
    max_tokens: Optional[int] = None, provider: Optional[str] = None,
) -> Optional[str]:
    """Single-shot completion over an attached DOCUMENT (atlas #652) — the same client/proxy/fallback
    path as :func:`call_llm`, but the user turn carries an Anthropic document block (base64 PDF) plus the
    instruction text. Used by the AI document parser (Claude reads the PDF directly — layout + OCR).
    Returns the model's text, or None when disabled. Raises on a hard provider error (the caller decides
    whether to fall back to Docling).

    Document blocks are Anthropic-specific, so a non-Anthropic provider returns None here — the caller
    then falls back to its non-LLM parser (Docling). Point the ``spec_extraction`` stage at Anthropic
    to use direct PDF reading."""
    import base64

    if _route_provider(provider, model) != "anthropic":
        logger.info("AI document parse skipped: provider is not Anthropic (falling back to Docling)")
        return None

    key = api_key or settings.ANTHROPIC_API_KEY
    if not (settings.SPEC_EXTRACTION_ENABLED and key):
        return None
    try:
        import anthropic  # lazy
    except ImportError:
        logger.warning("anthropic package not installed; AI document parse disabled")
        return None

    from . import llm_proxy
    mdl = model or settings.SPEC_EXTRACTION_MODEL
    b64 = base64.standard_b64encode(document).decode("ascii")
    content = [
        {"type": "document", "source": {"type": "base64", "media_type": media_type, "data": b64}},
        {"type": "text", "text": user},
    ]

    def _do(use_proxy: bool) -> Optional[str]:
        if use_proxy:
            client = anthropic.Anthropic(api_key=llm_proxy.current_key(), base_url=llm_proxy.anthropic_base_url())
            extra = llm_proxy.tags_header(stage, workspace_slug or llm_proxy.current_ws()) or None
        else:
            client = anthropic.Anthropic(api_key=key)
            extra = None
        resp = client.messages.create(
            model=mdl, max_tokens=max_tokens or _MAX_TOKENS, system=system,
            messages=[{"role": "user", "content": content}], extra_headers=extra,
        )
        parts = [block.text for block in resp.content if getattr(block, "type", None) == "text"]
        return "".join(parts) if parts else None

    use_proxy = llm_proxy.enabled()
    try:
        return _do(use_proxy)
    except Exception as e:
        if use_proxy and llm_proxy.is_connection_error(e):
            logger.warning("call_llm_document proxy unreachable; falling back to direct provider", exc_info=True)
            return _do(False)
        raise


def stream_llm(
    system: str,
    user: str,
    *,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    on_delta: Optional[Callable[[str, str], None]] = None,
    thinking: bool = True,
    stage: Optional[str] = None,
    workspace_slug: Optional[str] = None,
    provider: Optional[str] = None,
) -> Optional[str]:
    """Streaming completion that surfaces the model's reasoning + answer incrementally.

    Calls ``on_delta(kind, text)`` for each streamed fragment — ``kind`` is ``"thinking"`` (an
    extended-thinking summary) or ``"text"`` (the answer) — and returns the full concatenated
    answer text (the non-thinking blocks), or ``None`` when disabled/failed. Same enablement
    gate and lazy-import / exception-safety contract as :func:`call_llm`, so a caller can swap
    one for the other.

    Thinking uses **adaptive thinking with a summarized display** — the current-model surface
    (Opus 4.6+, Sonnet 5, Fable 5). ``budget_tokens`` is deliberately NOT used: it is removed on
    Opus 4.7/4.8, Sonnet 5, and Fable 5 and returns a 400. If a (very old) model rejects the
    thinking config, we retry once without it so it still streams an answer; any other failure
    returns ``None`` like ``call_llm``.

    ``provider`` selects the backend (else inferred from the model id, else Anthropic). Anthropic
    streams via the native SDK below (with thinking); google/openai/openrouter stream through
    LiteLLM (text deltas only — thinking is an Anthropic feature).
    """
    prov = _route_provider(provider, model)
    if prov != "anthropic":
        if not settings.SPEC_EXTRACTION_ENABLED:
            logger.info("stream_llm skipped: extraction disabled")
            return None
        return _stream_litellm(system, user, provider=prov, model=model, api_key=api_key,
                               on_delta=on_delta, stage=stage, workspace_slug=workspace_slug)

    key = api_key or settings.ANTHROPIC_API_KEY
    if not (settings.SPEC_EXTRACTION_ENABLED and key):
        logger.info("stream_llm skipped: no Anthropic key (workspace or env) or extraction disabled")
        return None

    try:
        import anthropic  # lazy: only needed when a key is configured
    except ImportError:
        logger.warning("anthropic package not installed; streaming LLM disabled")
        return None

    from . import llm_proxy
    mdl = model or settings.SPEC_EXTRACTION_MODEL

    def _run(client, with_thinking: bool, extra_headers) -> str:
        kwargs = dict(
            model=mdl,
            max_tokens=_STREAM_MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        if with_thinking:
            # display "summarized" so the streamed thinking blocks carry readable text; the
            # default ("omitted") streams empty thinking deltas — a long pause, not a reasoning trace.
            kwargs["thinking"] = {"type": "adaptive", "display": "summarized"}
        if extra_headers:
            kwargs["extra_headers"] = extra_headers
        parts: list[str] = []
        with client.messages.stream(**kwargs) as stream:
            for event in stream:
                if getattr(event, "type", None) != "content_block_delta":
                    continue
                delta = getattr(event, "delta", None)
                dtype = getattr(delta, "type", None)
                if dtype == "thinking_delta":
                    if on_delta:
                        on_delta("thinking", delta.thinking)
                elif dtype == "text_delta":
                    parts.append(delta.text)
                    if on_delta:
                        on_delta("text", delta.text)
        return "".join(parts)

    def _attempt(use_proxy: bool) -> str:
        if use_proxy:
            client = anthropic.Anthropic(api_key=llm_proxy.current_key(), base_url=llm_proxy.anthropic_base_url())
            extra = llm_proxy.tags_header(stage, workspace_slug or llm_proxy.current_ws()) or None
        else:
            client = anthropic.Anthropic(api_key=key)
            extra = None
        try:
            return _run(client, thinking, extra)
        except Exception as first:
            # A thinking-config rejection is a 400 raised before any delta, so a plain retry can't
            # double-emit. Retry once without thinking (may raise → handled by the caller).
            if thinking and not llm_proxy.is_connection_error(first):
                logger.warning("stream_llm retrying without thinking: %s", first)
                return _run(client, False, extra)
            raise

    use_proxy = llm_proxy.enabled()
    try:
        return _attempt(use_proxy)
    except Exception as e:  # network / API errors must never crash the caller
        # Fall back to the direct call ONLY when the proxy was unreachable — a proxy HTTP error
        # (e.g. 429 budget-exceeded) must NOT bypass to the provider.
        if use_proxy and llm_proxy.is_connection_error(e):
            logger.warning("stream_llm proxy unreachable; falling back to the direct provider call", exc_info=True)
            try:
                return _attempt(False)
            except Exception:
                logger.exception("stream_llm failed (direct fallback)")
                return None
        logger.exception("stream_llm failed")
        return None
