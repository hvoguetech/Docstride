"""Provider registry — resolve a ``SyncProvider`` by its stable key.

Providers are stateless (the connection/token is passed per call), so one shared instance
per provider is fine. Jira registers here in P5.
"""

from __future__ import annotations

from .linear_provider import LinearProvider
from .provider import SyncProvider

_PROVIDERS: dict[str, SyncProvider] = {
    "linear": LinearProvider(),
}


def get_provider(provider_key: str) -> SyncProvider:
    provider = _PROVIDERS.get(provider_key)
    if provider is None:
        raise ValueError(f"unknown sync provider: {provider_key!r}")
    return provider
