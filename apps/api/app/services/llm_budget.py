"""Per-workspace LiteLLM Proxy virtual keys + budgets (atlas #490 P3 / #493).

Each workspace gets its own proxy virtual key (alias ``ws-<slug>``) so the proxy meters spend and
enforces a budget PER WORKSPACE. All workspaces share the platform provider keys held by the proxy
(verified: every #356 anthropic/openai key == the platform key), so a virtual key needs no
per-workspace provider credential — it's purely the metering/budget/attribution handle.

Admin ops (mint / update / read spend) use the proxy MASTER key. Provisioning is idempotent: the
minted key is Fernet-encrypted onto the workspace and reused. No-ops cleanly when the proxy isn't
configured, so nothing here can break a request.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Optional

from ..core.config import settings
from ..core.crypto import encrypt_secret, decrypt_secret

logger = logging.getLogger(__name__)

_BUDGET_DURATION = "30d"  # rolling monthly window the proxy resets spend against


def _master_key() -> Optional[str]:
    return settings.LLM_PROXY_MASTER_KEY or settings.LLM_PROXY_API_KEY


def admin_enabled() -> bool:
    return bool(settings.LLM_PROXY_URL and _master_key())


def key_alias(slug: str) -> str:
    return f"ws-{slug}"


def _admin(method: str, path: str, body: Optional[dict] = None) -> Optional[dict]:
    """Call the proxy admin API with the master key. Returns parsed JSON or raises."""
    import httpx
    url = settings.LLM_PROXY_URL.rstrip("/") + path
    headers = {"Authorization": f"Bearer {_master_key()}", "Content-Type": "application/json"}
    resp = httpx.request(method, url, headers=headers, json=body, timeout=30)
    resp.raise_for_status()
    return resp.json() if resp.content else None


def workspace_virtual_key(workspace) -> Optional[str]:
    """The workspace's stored virtual key (decrypted), or None if not provisioned."""
    enc = getattr(workspace, "llm_virtual_key_enc", None)
    return decrypt_secret(enc) if enc else None


def ensure_workspace_key(db, workspace) -> Optional[str]:
    """Return the workspace's proxy virtual key, minting + storing it on first use.
    Idempotent (reuses the stored key). None when the proxy/admin key isn't configured."""
    if not admin_enabled():
        return None
    existing = workspace_virtual_key(workspace)
    if existing:
        return existing
    body: dict = {"key_alias": key_alias(workspace.slug), "budget_duration": _BUDGET_DURATION,
                  "metadata": {"workspace_slug": workspace.slug}}
    budget = getattr(workspace, "llm_monthly_budget_usd", None)
    if budget is not None:
        body["max_budget"] = float(budget)
    try:
        resp = _admin("POST", "/key/generate", body)
    except Exception:
        logger.exception("mint virtual key failed for workspace %s", workspace.slug)
        return None
    key = (resp or {}).get("key")
    if not key:
        logger.warning("proxy /key/generate returned no key for %s", workspace.slug)
        return None
    workspace.llm_virtual_key_enc = encrypt_secret(key)
    db.add(workspace)
    db.commit()
    return key


def set_workspace_budget(db, workspace, monthly_usd: Optional[Decimal]) -> None:
    """Set (or clear, with None) the workspace's monthly LLM budget and push it to its virtual key."""
    workspace.llm_monthly_budget_usd = monthly_usd
    db.add(workspace)
    db.commit()
    if not admin_enabled():
        return
    vk = ensure_workspace_key(db, workspace)
    if not vk:
        return
    try:
        _admin("POST", "/key/update", {
            "key": vk,
            "max_budget": (float(monthly_usd) if monthly_usd is not None else None),
            "budget_duration": _BUDGET_DURATION,
        })
    except Exception:
        logger.exception("update budget on virtual key failed for workspace %s", workspace.slug)


def workspace_key_info(workspace) -> Optional[dict]:
    """Read spend + budget for the workspace's virtual key from the proxy ({spend, max_budget}),
    or None when unprovisioned / proxy off."""
    vk = workspace_virtual_key(workspace)
    if not vk or not admin_enabled():
        return None
    try:
        resp = _admin("GET", f"/key/info?key={vk}", None)
        info = (resp or {}).get("info", {}) or {}
        return {"spend": info.get("spend"), "max_budget": info.get("max_budget")}
    except Exception:
        logger.exception("read key info failed for workspace %s", workspace.slug)
        return None
