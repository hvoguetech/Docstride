"""Route platform LLM calls through the self-hosted LiteLLM Proxy for spend tracking (atlas #490).

Behind ``LLM_PROXY_ENABLED``. When on, calls go to the proxy (which holds the provider keys and
meters every call) instead of straight to the provider; each call carries attribution tags
(``stage:<feature>`` [+ ``ws:<slug>``]) so the proxy's spend ledger slices by feature/model.
Workspace + user attribution becomes native in P3 via per-workspace virtual keys.

Transport is deliberately minimal so the critical Builder path is low-risk:
  * Anthropic SDK (``llm.py``): just point ``base_url`` at ``<proxy>/anthropic`` + use the proxy
    key; streaming + thinking event parsing is unchanged. Tags ride an ``x-litellm-tags`` header.
  * litellm.completion/embedding (``llm_router.py``): ``model="litellm_proxy/<m>"`` + ``api_base``
    + ``api_key`` + ``metadata.tags``.

Callers fall back to the direct provider call if the proxy errors, so an outage never breaks AI.
"""

from __future__ import annotations

from typing import Optional

from ..core.config import settings


def enabled() -> bool:
    return bool(settings.LLM_PROXY_ENABLED and settings.LLM_PROXY_URL and settings.LLM_PROXY_API_KEY)


def _tags(stage: Optional[str], workspace_slug: Optional[str]) -> list[str]:
    tags: list[str] = []
    if stage:
        tags.append(f"stage:{stage}")
    if workspace_slug:
        tags.append(f"ws:{workspace_slug}")
    return tags


def tags_header(stage: Optional[str], workspace_slug: Optional[str]) -> dict:
    """`x-litellm-tags` header for the Anthropic passthrough (empty dict when no tags)."""
    tags = _tags(stage, workspace_slug)
    return {"x-litellm-tags": ",".join(tags)} if tags else {}


def metadata(stage: Optional[str], workspace_slug: Optional[str]) -> dict:
    """`metadata` block for litellm.completion/embedding (tags → request_tags in the ledger)."""
    tags = _tags(stage, workspace_slug)
    return {"tags": tags} if tags else {}


def anthropic_base_url() -> str:
    return settings.LLM_PROXY_URL.rstrip("/") + "/anthropic"


def proxy_model(model: str) -> str:
    """Prefix a model id so litellm routes it to our proxy (litellm_proxy/<model>)."""
    return model if model.startswith("litellm_proxy/") else f"litellm_proxy/{model}"
