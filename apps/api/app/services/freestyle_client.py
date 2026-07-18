"""Freestyle client — provision a live preview via the orchestrator (atlas #259).

Freestyle's SDK is Node and the orchestrator is Node, so the real integration lives there
(``orchestrator/src/freestyle.ts`` → the current ``freestyle`` SDK: a persistent VM whose domain
serves the app). This Python client just calls the orchestrator's ``/preview`` — the same way
``orchestrator_client`` calls ``/run`` — so we never guess Freestyle's API from Python.

Enabled when ``ORCHESTRATOR_URL`` is set (the orchestrator holds the real FREESTYLE_API_KEY);
disabled → no-op. ``create_preview → {env_id, preview_url}`` is the contract the rest depends on.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    return bool(settings.ORCHESTRATOR_URL)


def _api(method: str, path: str, body: Optional[dict] = None, timeout: float = 60.0) -> Optional[dict]:
    url = settings.ORCHESTRATOR_URL.rstrip("/") + path
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if settings.ORCHESTRATOR_INTERNAL_SECRET:
        headers["Authorization"] = f"Bearer {settings.ORCHESTRATOR_INTERNAL_SECRET}"
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode() or "{}")
    except Exception as e:
        logger.error("freestyle_client %s %s failed: %s", method, path, e)
        return None


def create_preview(*, repo_url: str, env: Optional[dict] = None, brief: Optional[str] = None,
                   run_id: Optional[str] = None) -> Optional[dict]:
    """Provision a live preview VM (via the orchestrator) and return ``{env_id, preview_url}`` —
    ``env_id`` is the Freestyle vmId, ``preview_url`` is its live domain. ``None`` when disabled /
    on failure."""
    if not is_enabled():
        logger.info("freestyle_client: ORCHESTRATOR_URL unset — preview env is a no-op")
        return None
    resp = _api("POST", "/preview",
                {"repoUrl": repo_url, "env": env or {}, "brief": brief, "runId": run_id})
    if not resp or not resp.get("previewUrl"):
        return None
    return {"env_id": resp.get("vmId"), "preview_url": resp.get("previewUrl")}


def promote(env_id: str, *, branch: str, message: str) -> Optional[dict]:
    """Commit + push a branch from the preview VM (the promote-to-PR gate). Routes through the
    orchestrator. ⚠️ The orchestrator-side git commit-push is not wired yet (returns None)."""
    if not is_enabled() or not env_id:
        return None
    resp = _api("POST", f"/preview/{env_id}/commit-push", {"branch": branch, "message": message})
    if resp is None:
        return None
    return {"branch": branch, "pr_url": resp.get("prUrl") or resp.get("url")}


def teardown(env_id: str) -> bool:
    """Destroy a preview VM (on spec done / cleanup)."""
    if not is_enabled() or not env_id:
        return False
    return _api("DELETE", f"/preview/{env_id}") is not None
