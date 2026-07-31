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

import contextvars
from typing import Optional

from ..core.config import settings

# Per-call attribution context (atlas #493): the ai-stage resolver sets this to the current
# workspace's slug + virtual key at its single choke point, so the seams below can bill spend to
# the WORKSPACE'S key (budget enforcement) + tag it — without threading through every caller.
# Best-effort: unset → the seams use the master key + no ws tag.
_ctx: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar("llm_proxy_ctx", default=None)


def set_workspace_context(workspace_slug: Optional[str], virtual_key: Optional[str]) -> None:
    _ctx.set({"slug": workspace_slug, "key": virtual_key})


def clear_workspace_context() -> None:
    _ctx.set(None)


def _ctx_get() -> dict:
    return _ctx.get() or {}


def current_key() -> Optional[str]:
    """The per-call proxy key: the current workspace's virtual key if set, else the master key."""
    return _ctx_get().get("key") or settings.LLM_PROXY_API_KEY


def current_ws() -> Optional[str]:
    return _ctx_get().get("slug")


def is_connection_error(exc: Exception) -> bool:
    """True when the proxy was UNREACHABLE (fall back to a direct provider call is safe). A proxy
    that RESPONDED with an HTTP status (4xx/5xx — incl. 429 budget-exceeded) is NOT a connection
    error: we must NOT fall back on those, or a budget cap could be bypassed."""
    if getattr(exc, "status_code", None) is not None or getattr(exc, "response", None) is not None:
        return False
    name = type(exc).__name__.lower()
    return "connection" in name or "timeout" in name or "connecterror" in name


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
