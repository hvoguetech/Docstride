"""Workspace Linear connection: OAuth credential resolution, signed state, token storage.

The platform owns one Linear OAuth app (env creds); each workspace owner authorizes it and
we keep a ``WorkspaceLinearConnection`` (the encrypted access token we call GraphQL with).
Mirrors the OAuth half of ``services/github_install.py``. Linear OAuth has no per-workspace
app config (env only) and tokens are long-lived, so there's no installation/token-minting
machinery — just store + read the granted token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.crypto import decrypt_secret, encrypt_secret
from ..models.sync_integration import WorkspaceLinearConnection

_STATE_MAX_AGE = 600   # 10 min — same CSRF/binding window as github_install


# ── platform OAuth app creds (env only) ──────────────────────────────────────────────
def oauth_credentials() -> dict:
    return {"client_id": settings.LINEAR_CLIENT_ID,
            "client_secret": settings.LINEAR_CLIENT_SECRET,
            "scopes": settings.LINEAR_OAUTH_SCOPES,
            "webhook_secret": settings.LINEAR_WEBHOOK_SECRET}


def oauth_configured() -> bool:
    creds = oauth_credentials()
    return bool(creds["client_id"] and creds["client_secret"])


def webhook_secret() -> Optional[str]:
    return settings.LINEAR_WEBHOOK_SECRET


# ── signed OAuth ``state`` (CSRF + workspace binding) — same scheme as github_install ──
def sign_state(workspace_id) -> str:
    payload = f"{workspace_id}:{int(time.time())}"
    sig = hmac.new(settings.SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{payload}:{sig}".encode()).decode()


def verify_state(token: str) -> Optional[str]:
    """Return the workspace id if ``token`` is a valid, unexpired state, else None."""
    try:
        raw = base64.urlsafe_b64decode(token.encode()).decode()
        workspace_id, ts, sig = raw.rsplit(":", 2)
    except (ValueError, TypeError):
        return None
    expected = hmac.new(settings.SECRET_KEY.encode(), f"{workspace_id}:{ts}".encode(),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    try:
        if int(time.time()) - int(ts) > _STATE_MAX_AGE:
            return None
    except ValueError:
        return None
    return workspace_id


# ── connection storage ────────────────────────────────────────────────────────────
def get_connection(db: Session, workspace_id) -> Optional[WorkspaceLinearConnection]:
    return (db.query(WorkspaceLinearConnection)
            .filter(WorkspaceLinearConnection.workspace_id == workspace_id).first())


def store_connection(db: Session, workspace_id, *, access_token: str,
                     refresh_token: Optional[str] = None, scope: Optional[str] = None,
                     expires_in: Optional[int] = None, org: Optional[dict] = None,
                     connected_by_id=None) -> WorkspaceLinearConnection:
    """Upsert the workspace's Linear connection from an OAuth token response + viewer org."""
    row = get_connection(db, workspace_id)
    if row is None:
        row = WorkspaceLinearConnection(workspace_id=workspace_id)
        db.add(row)
    row.access_token_enc = encrypt_secret(access_token)
    if refresh_token is not None:
        row.refresh_token_enc = encrypt_secret(refresh_token)
    row.scope = scope
    if expires_in:
        try:
            row.expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))
        except (ValueError, TypeError):
            pass
    if org:
        row.linear_org_id = org.get("id")
        row.linear_org_name = org.get("name")
    if connected_by_id is not None:
        row.connected_by_id = connected_by_id
    db.flush()
    return row


def access_token(db: Session, workspace_id) -> Optional[str]:
    row = get_connection(db, workspace_id)
    return decrypt_secret(row.access_token_enc) if row and row.access_token_enc else None


def workspace_connected(db: Session, workspace_id) -> bool:
    """Cheap existence check for status/UI gating — does not decrypt the token."""
    return get_connection(db, workspace_id) is not None


def resolve_workspace_by_org(db: Session, org_id: str) -> Optional[str]:
    """The workspace whose connection is bound to this Linear org — routes inbound webhooks
    (P3) to the right tenant. Returns None if no connection matches."""
    if not org_id:
        return None
    row = (db.query(WorkspaceLinearConnection)
           .filter(WorkspaceLinearConnection.linear_org_id == org_id).first())
    return row.workspace_id if row else None


def disconnect(db: Session, workspace_id) -> bool:
    """Remove the workspace's Linear connection. Returns True if a row was removed."""
    row = get_connection(db, workspace_id)
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True
