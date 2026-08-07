"""Thin Vercel REST client — create/find a project for the migration target (spec v3 Provision).

Network I/O isolated here so the Provision engine stays testable. Auth is the user's Vercel
access token (provided per migration, stored encrypted); optional ``team_id`` scopes to a team.
"""

from __future__ import annotations

import logging
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

VERCEL_API = "https://api.vercel.com"
_TIMEOUT = 30.0


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _params(team_id: Optional[str]) -> dict:
    return {"teamId": team_id} if team_id else {}


def find_project(token: str, name: str, team_id: Optional[str] = None) -> Optional[dict]:
    """Return {id, name} if a project with this name already exists (idempotency), else None."""
    r = httpx.get(f"{VERCEL_API}/v9/projects/{name}", params=_params(team_id),
                  headers=_headers(token), timeout=_TIMEOUT)
    if r.status_code == 200:
        d = r.json()
        return {"id": d.get("id"), "name": d.get("name")}
    return None


def create_project(token: str, name: str, *, framework: Optional[str] = None,
                   team_id: Optional[str] = None) -> dict:
    """Create a Vercel project. ``framework`` is a Vercel slug (e.g. 'vite') or None to auto-detect.
    Raises httpx.HTTPStatusError on failure. Returns {id, name}."""
    body: dict = {"name": name}
    if framework:
        body["framework"] = framework
    r = httpx.post(f"{VERCEL_API}/v11/projects", params=_params(team_id),
                   headers=_headers(token), json=body, timeout=_TIMEOUT)
    r.raise_for_status()
    d = r.json()
    return {"id": d.get("id"), "name": d.get("name")}


def set_env(token: str, project_id: str, key: str, value: str, *,
            targets: tuple = ("production", "preview", "development"),
            team_id: Optional[str] = None, env_type: str = "encrypted") -> dict:
    """Upsert an environment variable on a Vercel project (Codemod env-only repoint, e.g. TanStack).
    ``upsert=true`` so re-runs are idempotent. Raises httpx.HTTPStatusError on failure."""
    params = _params(team_id)
    params["upsert"] = "true"
    body = {"key": key, "value": value, "type": env_type, "target": list(targets)}
    r = httpx.post(f"{VERCEL_API}/v10/projects/{project_id}/env", params=params,
                   headers=_headers(token), json=body, timeout=_TIMEOUT)
    r.raise_for_status()
    return r.json()


def whoami(token: str) -> Optional[dict]:
    """Validate a token: GET /v2/user → the account, or None if the token is bad."""
    r = httpx.get(f"{VERCEL_API}/v2/user", headers=_headers(token), timeout=_TIMEOUT)
    if r.status_code == 200:
        return r.json().get("user") or r.json()
    return None
