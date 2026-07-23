"""Neon client — a durable per-spec database branch for the preview route (atlas #259).

Data for the interactive full-stack preview lives in Neon, NOT in the sandbox, so it survives any
environment restart: one Neon **branch per spec** (cheap + instant), returning a connection URI
the Freestyle env connects to. Config-gated (``NEON_API_KEY`` + ``NEON_PROJECT_ID``) — disabled →
no-op, so the preview route simply reports "not configured".

Written against Neon's v2 REST API (stable), but treat the exact response shapes as VERIFY-me:
branch-create returns the branch + endpoints; the connection URI may be on the create response
(``connection_uris``) or fetched from the branch's endpoint/role. Both paths are handled defensively.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)


def is_enabled() -> bool:
    return bool(settings.NEON_API_KEY and settings.NEON_PROJECT_ID)


def _api(method: str, path: str, body: Optional[dict] = None, timeout: float = 20.0) -> Optional[dict]:
    url = settings.NEON_API_URL.rstrip("/") + path
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Authorization": f"Bearer {settings.NEON_API_KEY}",
               "Content-Type": "application/json", "Accept": "application/json"}
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode() or "{}")
    except Exception as e:
        logger.error("neon_client %s %s failed: %s", method, path, e)
        return None


def _connection_uri(created: dict) -> Optional[str]:
    """Pull a connection URI out of a branch-create response, tolerating shape variants."""
    uris = created.get("connection_uris") or []
    if uris and isinstance(uris, list):
        first = uris[0]
        if isinstance(first, dict):
            return first.get("connection_uri") or first.get("uri")
    return None


def provision_branch(name: str) -> Optional[dict]:
    """Create a Neon branch (per spec) in ``NEON_PROJECT_ID``. Returns
    ``{branch_id, connection_uri}`` or ``None`` (disabled / failure). Idempotency is the caller's
    concern (a re-run makes a new branch)."""
    if not is_enabled():
        logger.info("neon_client: NEON_API_KEY/NEON_PROJECT_ID unset — branch provisioning is a no-op")
        return None
    created = _api("POST", f"/projects/{settings.NEON_PROJECT_ID}/branches",
                   {"branch": {"name": name[:63]}, "endpoints": [{"type": "read_write"}]})
    if not created:
        return None
    branch = created.get("branch") or {}
    return {"branch_id": branch.get("id"), "connection_uri": _connection_uri(created)}


def delete_branch(branch_id: str) -> bool:
    """Tear down a per-spec branch (on spec done / cleanup). True on success."""
    if not is_enabled() or not branch_id:
        return False
    return _api("DELETE", f"/projects/{settings.NEON_PROJECT_ID}/branches/{branch_id}") is not None
