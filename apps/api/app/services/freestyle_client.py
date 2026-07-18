"""Freestyle client — a persistent full-stack dev env with a live preview URL (atlas #259).

The interactive route's compute: create a persistent environment for a repo (with the per-spec
Neon ``DATABASE_URL`` injected), run the full stack, and expose a preview URL a human iterates
against. Config-gated (``FREESTYLE_API_KEY``) — disabled → no-op.

⚠️ INTEGRATION POINT — VERIFY AGAINST FREESTYLE'S DOCS. The exact endpoints, request/response
shapes, and auth below are a best-effort placeholder, NOT a validated integration. Keep the
method contract (``create_preview`` → ``{env_id, preview_url}``, ``teardown``) and swap the HTTP
bodies for the real API. The rest of the platform only depends on that contract, not the wire
format — so this is the one file to fix when wiring real creds.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    return bool(settings.FREESTYLE_API_KEY)


def _api(method: str, path: str, body: Optional[dict] = None, timeout: float = 30.0) -> Optional[dict]:
    url = settings.FREESTYLE_API_URL.rstrip("/") + path
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Authorization": f"Bearer {settings.FREESTYLE_API_KEY}",
               "Content-Type": "application/json", "Accept": "application/json"}
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode() or "{}")
    except Exception as e:
        logger.error("freestyle_client %s %s failed: %s", method, path, e)
        return None


def create_preview(*, repo_url: str, env: Optional[dict] = None, brief: Optional[str] = None,
                   run_id: Optional[str] = None) -> Optional[dict]:
    """Create/start a persistent dev env for ``repo_url`` with ``env`` (e.g. DATABASE_URL) injected
    and ``brief`` (the spec/prompt the agent builds from) → ``{env_id, preview_url}`` or ``None``.

    ⚠️ VERIFY: endpoint + payload are placeholders for the real Freestyle API."""
    if not is_enabled():
        logger.info("freestyle_client: FREESTYLE_API_KEY unset — preview env is a no-op")
        return None
    # --- placeholder request; replace with the real Freestyle create-dev-server call ---
    resp = _api("POST", "/v1/dev-servers", {
        "repoUrl": repo_url,
        "env": env or {},
        "brief": brief,      # the spec/prompt the Freestyle agent builds against
        "runId": run_id,     # so Freestyle can push agent events back to /runs/{run_id}/agent-events
    })
    if not resp:
        return None
    return {"env_id": resp.get("id") or resp.get("devServerId"),
            "preview_url": resp.get("previewUrl") or resp.get("url")}


def promote(env_id: str, *, branch: str, message: str) -> Optional[dict]:
    """Commit the env's working tree and push ``branch`` (the promote-to-PR gate's mechanism) →
    ``{branch, pr_url?}`` or ``None``. ⚠️ VERIFY endpoint against Freestyle's git API."""
    if not is_enabled() or not env_id:
        return None
    resp = _api("POST", f"/v1/dev-servers/{env_id}/commit-push",
                {"branch": branch, "message": message})
    if resp is None:
        return None
    return {"branch": branch, "pr_url": resp.get("prUrl") or resp.get("url")}


def teardown(env_id: str) -> bool:
    """Destroy a preview env (on spec done / cleanup). True on success. ⚠️ VERIFY endpoint."""
    if not is_enabled() or not env_id:
        return False
    return _api("DELETE", f"/v1/dev-servers/{env_id}") is not None
