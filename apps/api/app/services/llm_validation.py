"""Validate a provider API key at config time (epic #356).

A cheap, side-effect-free auth probe so a bad/rotated key is rejected when it's saved — not
silently at runtime inside an AI stage. Kept as a small seam so tests monkeypatch it instead
of hitting the network. Uses a metadata call (``models.list``) that authenticates without
spending tokens; lazy imports so the app runs without the SDKs.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class LLMKeyError(ValueError):
    """Raised when a provider rejects the supplied key (bad/expired/wrong scope)."""


def validate_provider_key(provider: str, api_key: str) -> None:
    """Probe ``api_key`` against ``provider``; raise :class:`LLMKeyError` if invalid.

    No-op for an empty key. Any provider/transport error is normalized to LLMKeyError so
    callers map it to a 4xx.
    """
    provider = (provider or "").lower()
    if not api_key or not api_key.strip():
        return
    key = api_key.strip()
    try:
        if provider == "anthropic":
            import anthropic  # lazy
            anthropic.Anthropic(api_key=key).models.list(limit=1)
        elif provider == "openai":
            import openai  # lazy
            openai.OpenAI(api_key=key).models.list()
        elif provider == "onyx":
            # Onyx keys aren't provider-probeable here; accept non-empty (validated on use).
            return
        else:
            raise LLMKeyError(f"unknown provider {provider!r}")
    except LLMKeyError:
        raise
    except Exception as e:  # provider auth error, network, missing SDK, etc.
        logger.info("AI key validation failed for provider=%s: %s", provider, e)
        raise LLMKeyError(f"{provider} key was rejected: {e}") from e
