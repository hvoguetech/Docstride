"""Connector OAuth2 consent flow (atlas #506) — the CE-compatible way to connect OAuth2 pieces.

Self-hosted Activepieces CE has no platform OAuth apps, so OAuth2 connectors use PER-CONNECTION
client credentials: the workspace owner registers an OAuth app at the provider, supplies its
``client_id``/``client_secret``, and consents. We never persist those between the two legs — the
whole context rides in a Fernet-encrypted, short-lived ``state`` param (stateless; no store, no
migration). Flow:

  POST /connector-oauth/start   (authed: owner) → returns the provider's authorize URL to open.
  GET  /connector-oauth/callback?code&state     → provider redirects here; we hand the code +
       client creds to AP, which exchanges them for tokens and stores the connection. We keep only
       a reference (our mapping row). Returns a tiny HTML page that notifies the opener + closes.

The callback path is FIXED (no ``{slug}``) so a single redirect URI can be registered per provider.
"""

from __future__ import annotations

import json
import logging
import time
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.crypto import encrypt_secret, decrypt_secret
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..services import activepieces_client as ap
from ..services import connector_engine
from .agents import _require_human, _require_owner
from .connectors import _connector_enabled

logger = logging.getLogger(__name__)

connector_oauth_router = APIRouter()

_STATE_TTL_SECONDS = 600  # 10 min to complete consent


def _ws_or_404(slug: str, db: Session) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return ws


def _redirect_url(request: Request) -> str:
    """The fixed OAuth callback URL — pinned via CONNECTOR_OAUTH_REDIRECT_BASE, else derived from
    the request. Stored in state so /start and /callback (AP's token exchange) use the identical value."""
    base = (settings.CONNECTOR_OAUTH_REDIRECT_BASE or "").rstrip("/") or str(request.base_url).rstrip("/")
    return f"{base}/api/v1/connector-oauth/callback"


class OAuthStartBody(BaseModel):
    slug: str
    connector_key: str
    piece_name: str
    display_name: str
    client_id: str
    client_secret: str
    scope: str | None = None       # optional override of the piece's default scope


@connector_oauth_router.post("/start")
async def oauth_start(body: OAuthStartBody, request: Request, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    """Begin an OAuth2 connect: validate + return the provider's authorize URL to open in a popup."""
    _require_human(current_user)
    ws = _ws_or_404(body.slug, db)
    _require_owner(ws, current_user)
    if not ap.is_configured():
        raise HTTPException(status_code=503, detail="The connector engine is not configured")
    if not _connector_enabled(body.connector_key):
        raise HTTPException(status_code=403, detail="This connector isn’t enabled for use")
    if not (body.client_id.strip() and body.client_secret.strip()):
        raise HTTPException(status_code=422, detail="Client ID and client secret are required")

    meta = ap.piece_oauth2_meta(body.piece_name)
    if not meta or not meta.get("auth_url"):
        raise HTTPException(status_code=422, detail="This connector isn’t an OAuth2 connector")
    if meta.get("pkce"):
        # PKCE providers need verifier round-tripping through AP's exchange — not wired yet.
        raise HTTPException(status_code=422, detail="This OAuth2 connector (PKCE) isn’t supported yet")

    scope = (body.scope or meta.get("scope") or "").strip()
    redirect_url = _redirect_url(request)
    state = encrypt_secret(json.dumps({
        "ws": str(ws.id), "ck": body.connector_key, "pn": body.piece_name,
        "dn": body.display_name.strip() or body.connector_key,
        "ci": body.client_id.strip(), "cs": body.client_secret,
        "sc": scope, "ru": redirect_url, "am": meta.get("authorization_method"),
        "uid": str(current_user.id), "exp": int(time.time()) + _STATE_TTL_SECONDS,
    }))
    params = {
        "response_type": "code", "client_id": body.client_id.strip(),
        "redirect_uri": redirect_url, "scope": scope, "state": state,
        "access_type": "offline", "prompt": "consent",   # Google: return a refresh token
    }
    return {"authorize_url": f"{meta['auth_url']}?{urlencode(params)}"}


def _result_page(ok: bool, message: str) -> HTMLResponse:
    """A minimal page that tells the opener window the outcome, then closes."""
    origin = ""
    fe = (settings.FRONTEND_BASE_URL or "").strip()
    if fe:
        s = urlsplit(fe)
        origin = f"{s.scheme}://{s.netloc}"
    payload = json.dumps({"source": "connector-oauth", "ok": ok, "message": message})
    target = json.dumps(origin) if origin else '"*"'
    html = f"""<!doctype html><html><body style="font-family:system-ui;padding:2rem;text-align:center">
<p>{'Connected — you can close this window.' if ok else 'Connection failed: ' + message}</p>
<script>
  try {{ if (window.opener) window.opener.postMessage({payload}, {target}); }} catch (e) {{}}
  setTimeout(function(){{ window.close(); }}, 400);
</script></body></html>"""
    return HTMLResponse(content=html)


@connector_oauth_router.get("/callback")
async def oauth_callback(request: Request, db: Session = Depends(get_db),
                         code: str | None = Query(None), state: str | None = Query(None),
                         error: str | None = Query(None)):
    """Provider redirect target: complete the connection via AP, then notify the opener + close."""
    if error:
        return _result_page(False, f"authorization denied ({error})")
    if not code or not state:
        return _result_page(False, "missing code/state")
    try:
        st = json.loads(decrypt_secret(state) or "{}")
    except Exception:
        return _result_page(False, "invalid or tampered state")
    if int(st.get("exp", 0)) < int(time.time()):
        return _result_page(False, "the connect request expired — try again")

    ws = db.query(Workspace).filter(Workspace.id == st.get("ws")).first()
    if not ws:
        return _result_page(False, "workspace not found")
    try:
        connector_engine.resolve_connector_engine().create_oauth2_connection(
            db, ws, connector_key=st["ck"], piece_name=st["pn"], display_name=st["dn"],
            client_id=st["ci"], client_secret=st["cs"], code=code, redirect_url=st["ru"],
            scope=st.get("sc", ""), authorization_method=st.get("am"), created_by_id=st.get("uid"),
        )
    except ap.ActivepiecesError as e:
        return _result_page(False, e.detail)
    except Exception:
        logger.exception("oauth callback: create_oauth2_connection failed")
        return _result_page(False, "could not complete the connection")
    return _result_page(True, "connected")
