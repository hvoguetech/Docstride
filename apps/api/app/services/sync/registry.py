"""Provider registry — the one place a ``provider`` key becomes a ``SyncProvider`` instance.

Kept separate from the engine so tests can inject a fake provider without importing the
network-bound Linear connector, and so Jira (P5) is a one-line addition here.
"""

from __future__ import annotations

from typing import Optional

from .provider import SyncProvider


def get_provider(provider_key: str) -> Optional[SyncProvider]:
    """Return a provider instance for a ``SYNC_PROVIDERS`` key, or ``None`` if unsupported."""
    if provider_key == "linear":
        from .linear import LinearProvider
        return LinearProvider()
    # "jira" lands in P5.
    return None
