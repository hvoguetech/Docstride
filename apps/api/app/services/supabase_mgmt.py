"""Thin Supabase Management API client — create the target managed project (spec v3 Provision, Situation B).

Used only when the source is Lovable Cloud (no own project): we create a fresh managed Supabase
project on the USER's Supabase account using their Management API token. Project creation is
async — the API returns a ref immediately; the project becomes healthy a few minutes later
(Transfer waits for that). Network I/O isolated here so the engine stays testable.
"""

from __future__ import annotations

import logging
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

SUPABASE_MGMT_API = "https://api.supabase.com"
_TIMEOUT = 30.0
DEFAULT_REGION = "us-east-1"


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def list_organizations(token: str) -> list[dict]:
    """[{id, name, ...}] for the token's account. Raises on auth failure."""
    r = httpx.get(f"{SUPABASE_MGMT_API}/v1/organizations", headers=_headers(token), timeout=_TIMEOUT)
    r.raise_for_status()
    return r.json() or []


def create_project(token: str, *, organization_id: str, name: str, db_pass: str,
                   region: str = DEFAULT_REGION, plan: str = "free") -> dict:
    """Create a managed Supabase project. Returns the API project object (its ``id`` is the ref).
    Raises httpx.HTTPStatusError on failure."""
    body = {
        "organization_id": organization_id,
        "name": name,
        "db_pass": db_pass,
        "region": region,
        "plan": plan,
    }
    r = httpx.post(f"{SUPABASE_MGMT_API}/v1/projects", headers=_headers(token), json=body, timeout=_TIMEOUT)
    r.raise_for_status()
    return r.json()


def get_project(token: str, ref: str) -> Optional[dict]:
    """Fetch a project (for status polling: 'ACTIVE_HEALTHY' | 'COMING_UP' | …), or None."""
    r = httpx.get(f"{SUPABASE_MGMT_API}/v1/projects/{ref}", headers=_headers(token), timeout=_TIMEOUT)
    return r.json() if r.status_code == 200 else None


def get_api_keys(token: str, ref: str) -> list[dict]:
    """[{name, api_key, …}] for the project — the target's client + service keys (Codemod repoint).
    ``name`` is 'anon'/'service_role' (legacy) or a 'sb_publishable_'/'sb_secret_' key (new scheme).
    Raises httpx.HTTPStatusError on failure."""
    r = httpx.get(f"{SUPABASE_MGMT_API}/v1/projects/{ref}/api-keys",
                  headers=_headers(token), timeout=_TIMEOUT)
    r.raise_for_status()
    return r.json() or []


def anon_key(keys: list[dict]) -> Optional[str]:
    """The publishable (client-safe) key from ``get_api_keys()`` output, across both key schemes:
    legacy name=='anon', or a new-scheme publishable key. Never the service_role/secret key."""
    for k in keys:
        if k.get("name") == "anon":
            return k.get("api_key")
    for k in keys:
        v = k.get("api_key") or ""
        if v.startswith("sb_publishable_") or "publishable" in (k.get("name") or "").lower():
            return v
    return None
