"""Thin LLM boundary for the spec-extraction agent (plan §9.4).

A single ``call_llm`` function is the *only* place the Anthropic client is touched.
It is imported lazily so the app (and the test suite) run without the ``anthropic``
package installed, and it no-ops (returns ``None``) when no API key is configured.
Tests monkeypatch ``call_llm`` to inject a canned response — the established
external-call idiom in this repo.
"""

from __future__ import annotations

import logging
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)

# Conservative cap; extraction prompts return compact JSON.
_MAX_TOKENS = 8192


def is_enabled() -> bool:
    """True when extraction may call the model using the PLATFORM env key (master switch +
    env key present). Per-workspace BYO keys are gated by the caller via the resolved key
    passed to ``call_llm`` (see services/workspace_llm.py)."""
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
