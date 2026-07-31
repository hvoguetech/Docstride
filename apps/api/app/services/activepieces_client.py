"""Activepieces CE client (atlas #505, P2) — drives the connector engine's connections API.

CE has no platform API key (that's EE), so we authenticate as a normal ADMIN service-account user
(``ACTIVEPIECES_SVC_EMAIL``/``PASSWORD``): sign in → session JWT → call ``/api/v1/app-connections``
with that bearer, exactly like the AP frontend does. The token is cached process-wide and refreshed
on expiry / 401.

Tenant isolation is AP-NATIVE: each workspace maps 1:1 to its own AP project (created on demand via
``create_project``; see the ``activepieces_projects`` mapping table + #503 revised design), so every
connection call is scoped to that project's id. The ``connector_connection`` mapping table still
records per-connection metadata, and we stamp a workspace-namespaced ``externalId`` for traceability.

Only ``SECRET_TEXT`` (API-key/token) connections are created here for now; OAuth2 connectors need
per-provider OAuth app credentials configured in AP first (a follow-up).
"""

from __future__ import annotations

import threading
import time
from typing import Optional

import httpx

from ..core.config import settings


class ActivepiecesError(Exception):
    """A connector-engine call failed. ``detail`` is safe to surface to the caller."""

    def __init__(self, detail: str, status_code: int = 502):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


_TOKEN_LOCK = threading.Lock()
_token: Optional[str] = None
_token_exp: float = 0.0


def is_configured() -> bool:
    # Project-per-workspace: we create AP projects on demand, so a global project id is NOT
    # required — only the instance URL + service-account creds.
    return bool(settings.ACTIVEPIECES_URL and settings.ACTIVEPIECES_SVC_EMAIL
               and settings.ACTIVEPIECES_SVC_PASSWORD)


def _base() -> str:
    return (settings.ACTIVEPIECES_URL or "").rstrip("/")


def _sign_in() -> str:
    """Fresh session token for the service account."""
    try:
        r = httpx.post(
            f"{_base()}/api/v1/authentication/sign-in",
            json={"email": settings.ACTIVEPIECES_SVC_EMAIL, "password": settings.ACTIVEPIECES_SVC_PASSWORD},
            timeout=20,
        )
        r.raise_for_status()
        tok = r.json().get("token")
        if not tok:
            raise ActivepiecesError("connector engine sign-in returned no token")
        return tok
    except httpx.HTTPError as e:
        raise ActivepiecesError(f"connector engine sign-in failed: {e}") from e


def _get_token(force: bool = False) -> str:
    global _token, _token_exp
    with _TOKEN_LOCK:
        if force or not _token or time.time() >= _token_exp:
            _token = _sign_in()
            # AP tokens last ~7 days; refresh well before. Re-auth is cheap.
            _token_exp = time.time() + 6 * 60 * 60
        return _token


def _request(method: str, path: str, *, params: dict | None = None, json: dict | None = None) -> httpx.Response:
    """Authenticated request with a one-shot re-auth on 401."""
    url = f"{_base()}{path}"
    for attempt in (1, 2):
        token = _get_token(force=(attempt == 2))
        try:
            r = httpx.request(method, url, params=params, json=json,
                              headers={"Authorization": f"Bearer {token}"}, timeout=25)
        except httpx.HTTPError as e:
            raise ActivepiecesError(f"connector engine unreachable: {e}") from e
        if r.status_code == 401 and attempt == 1:
            continue  # token expired/invalid — refresh and retry once
        return r
    return r  # pragma: no cover


def create_project(*, display_name: str, external_id: str) -> str:
    """Create a fresh AP project (our per-workspace tenant boundary) and return its id.

    ``external_id`` is the workspace id — AP enforces its uniqueness, so a duplicate create is a
    conflict we surface. CE exposes multi-project via the API even though the management UI is EE."""
    body = {"displayName": display_name, "externalId": external_id}
    r = _request("POST", "/api/v1/projects", json=body)
    if r.status_code >= 400:
        detail = "could not create connector project"
        try:
            j = r.json()
            detail = j.get("message") or j.get("error") or detail
        except Exception:
            pass
        raise ActivepiecesError(f"{detail}", status_code=400 if r.status_code < 500 else 502)
    pid = (r.json() or {}).get("id")
    if not pid:
        raise ActivepiecesError("connector project create returned no id")
    return pid


def find_project_by_external_id(external_id: str) -> Optional[str]:
    """Return the AP project id whose externalId matches, or None. Lets us recover the mapping if our
    row was lost but AP already has the project (externalId = workspace id is our idempotency key)."""
    r = _request("GET", "/api/v1/projects", params={"externalId": external_id, "limit": 1})
    if r.status_code >= 400:
        return None
    for p in (r.json() or {}).get("data") or []:
        if p.get("externalId") == external_id:
            return p.get("id")
    return None


def list_connections(project_id: str) -> list[dict]:
    """All connections in the workspace's AP project. Callers reconcile against the mapping table."""
    r = _request("GET", "/api/v1/app-connections", params={"projectId": project_id, "limit": 100})
    if r.status_code >= 400:
        raise ActivepiecesError(f"list connections failed ({r.status_code})")
    return (r.json() or {}).get("data") or []


def create_secret_text_connection(*, project_id: str, piece_name: str, display_name: str, external_id: str, secret: str) -> dict:
    """Create a SECRET_TEXT (API-key/token) connection in the workspace's AP project. ``external_id``
    is our workspace-namespaced id (the tenant tag). Returns the created connection (incl. its ``id``)."""
    body = {
        "displayName": display_name,
        "pieceName": piece_name,
        "projectId": project_id,
        "externalId": external_id,
        "type": "SECRET_TEXT",
        "value": {"type": "SECRET_TEXT", "secret_text": secret},
    }
    r = _request("POST", "/api/v1/app-connections", json=body)
    if r.status_code >= 400:
        # Surface AP's validation message (e.g. a bad key) without leaking internals.
        detail = "could not create connection"
        try:
            j = r.json()
            detail = j.get("message") or j.get("error") or detail
        except Exception:
            pass
        raise ActivepiecesError(f"{detail}", status_code=400 if r.status_code < 500 else 502)
    return r.json()


def delete_connection(connection_id: str) -> None:
    r = _request("DELETE", f"/api/v1/app-connections/{connection_id}")
    # 404 is fine (already gone) — treat as success so our mapping row can be cleaned up.
    if r.status_code >= 400 and r.status_code != 404:
        raise ActivepiecesError(f"delete connection failed ({r.status_code})")
