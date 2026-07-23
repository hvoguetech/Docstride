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


def call_llm(
    system: str, user: str, *, model: Optional[str] = None, api_key: Optional[str] = None,
) -> Optional[str]:
    """Single-shot completion. Returns the model's text, or None when disabled/failed.

    ``api_key`` is the resolved key for this call (a workspace's BYO key when set);
    falls back to the platform env key. The master switch (SPEC_EXTRACTION_ENABLED) still
    applies. Kept synchronous so callers can run it inside ``asyncio.to_thread``.
    """
    key = api_key or settings.ANTHROPIC_API_KEY
    if not (settings.SPEC_EXTRACTION_ENABLED and key):
        logger.info("LLM call skipped: no Anthropic key (workspace or env) or extraction disabled")
        return None

    try:
        import anthropic  # lazy: only needed when a key is configured
    except ImportError:
        logger.warning("anthropic package not installed; spec extraction disabled")
        return None

    client = anthropic.Anthropic(api_key=key)
    try:
        resp = client.messages.create(
            model=model or settings.SPEC_EXTRACTION_MODEL,
            max_tokens=_MAX_TOKENS,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
    except Exception:  # network / API errors must never crash the request that triggered us
        logger.exception("LLM call failed during spec extraction")
        return None

    # Concatenate text blocks from the response.
    parts = [block.text for block in resp.content if getattr(block, "type", None) == "text"]
    return "".join(parts) if parts else None


def stream_llm(
    system: str,
    user: str,
    *,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    on_delta: Optional[Callable[[str, str], None]] = None,
    thinking: bool = True,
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
    """
    key = api_key or settings.ANTHROPIC_API_KEY
    if not (settings.SPEC_EXTRACTION_ENABLED and key):
        logger.info("stream_llm skipped: no Anthropic key (workspace or env) or extraction disabled")
        return None

    try:
        import anthropic  # lazy: only needed when a key is configured
    except ImportError:
        logger.warning("anthropic package not installed; streaming LLM disabled")
        return None

    client = anthropic.Anthropic(api_key=key)
    mdl = model or settings.SPEC_EXTRACTION_MODEL

    def _run(with_thinking: bool) -> str:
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

    try:
        return _run(with_thinking=thinking)
    except Exception as first:  # network / API errors must never crash the caller
        # A thinking-config rejection is a 400 raised before any delta, so a plain retry can't
        # double-emit. Any other failure (or a failed retry) degrades to None.
        if thinking:
            try:
                logger.warning("stream_llm retrying without thinking: %s", first)
                return _run(with_thinking=False)
            except Exception:
                logger.exception("stream_llm failed (no-thinking retry)")
                return None
        logger.exception("stream_llm failed")
        return None
