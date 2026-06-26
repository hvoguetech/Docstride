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
    """True when extraction may call the model (master switch + key present)."""
    return bool(settings.SPEC_EXTRACTION_ENABLED and settings.ANTHROPIC_API_KEY)


def call_llm(system: str, user: str, *, model: Optional[str] = None) -> Optional[str]:
    """Single-shot completion. Returns the model's text, or None when disabled/failed.

    Kept synchronous so callers can run it inside ``asyncio.to_thread`` without
    juggling an async client; the extraction trigger does exactly that.
    """
    if not is_enabled():
        logger.info("spec extraction skipped: ANTHROPIC_API_KEY unset or extraction disabled")
        return None

    try:
        import anthropic  # lazy: only needed when a key is configured
    except ImportError:
        logger.warning("anthropic package not installed; spec extraction disabled")
        return None

    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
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
