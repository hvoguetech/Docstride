"""Linear integration: per-workspace OAuth connect + team/state discovery.

One platform Linear OAuth app (env creds): a workspace owner clicks "Connect Linear",
authorizes, and Linear redirects back with a code we exchange for an access token stored
per workspace (encrypted). We then read the org's teams + workflow states to drive the
Repository↔team mapping (P2). The inbound webhook receiver lands in P3.

* ``linear_ws_router``    → /workspaces/{slug}/linear   (owner-authed: status, teams, states, disconnect)
* ``linear_oauth_router`` → /linear/oauth/callback       (Linear post-authorize redirect; no user auth)
"""

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..schemas.linear import LinearConnectionStatus, LinearTeam, LinearWorkflowState
from ..services import linear_install
from ..services.connectors import linear_api
from ..services.sync import dispatch

logger = logging.getLogger(__name__)

linear_ws_router = APIRouter()
linear_oauth_router = APIRouter()
linear_webhook_router = APIRouter()


def _ws_owner_or_403(slug: str, db: Session, current_user: User) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if ws.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner can manage Linear")
    return ws


def _require_token(slug: str, db: Session, current_user: User) -> tuple[Workspace, str]:
    ws = _ws_owner_or_403(slug, db, current_user)
    token = linear_install.access_token(db, ws.id)
    if not token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Linear is not connected for this workspace")
    return ws, token


def _oauth_redirect_uri(request: Request) -> str:
    return settings.LINEAR_OAUTH_REDIRECT_URI or str(request.url_for("linear_oauth_callback"))


@linear_ws_router.get("", response_model=LinearConnectionStatus)
async def linear_status(slug: str, request: Request, db: Session = Depends(get_db),
                        current_user: User = Depends(get_current_user)):
    """Connection state (owner only) — includes the "Connect Linear" authorize URL."""
    ws = _ws_owner_or_403(slug, db, current_user)
    conn = linear_install.get_connection(db, ws.id)
    configured = linear_install.oauth_configured()
    authorize_url = None
    if configured:
        oc = linear_install.oauth_credentials()
        authorize_url = linear_api.oauth_authorize_url(
            client_id=oc["client_id"], redirect_uri=_oauth_redirect_uri(request),
            state=linear_install.sign_state(ws.id), scopes=oc["scopes"])
    return LinearConnectionStatus(
        configured=configured,
        connected=conn is not None,
        org_id=conn.linear_org_id if conn else None,
        org_name=conn.linear_org_name if conn else None,
        scope=conn.scope if conn else None,
        authorize_url=authorize_url,
    )


@linear_ws_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def linear_disconnect(slug: str, db: Session = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    """Disconnect the workspace's Linear account (owner only)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    linear_install.disconnect(db, ws.id)
    db.commit()


@linear_ws_router.get("/teams", response_model=list[LinearTeam])
async def linear_teams(slug: str, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    """Teams the connection can see — the Repository↔team mapping picker."""
    _ws, token = _require_token(slug, db, current_user)
    return [LinearTeam(id=t["id"], name=t.get("name") or "", key=t.get("key"))
            for t in linear_api.list_teams(token)]


@linear_ws_router.get("/teams/{team_id}/states", response_model=list[LinearWorkflowState])
async def linear_team_states(slug: str, team_id: str, db: Session = Depends(get_db),
                             current_user: User = Depends(get_current_user)):
    """A team's workflow states — the options for building the atlas↔Linear status_map."""
    _ws, token = _require_token(slug, db, current_user)
    return [LinearWorkflowState(id=s["id"], name=s.get("name") or "", type=s.get("type"),
                                position=s.get("position"))
            for s in linear_api.list_workflow_states(token, team_id)]


@linear_oauth_router.get("/oauth/callback", name="linear_oauth_callback")
async def linear_oauth_callback(request: Request, code: str = None, state: str = None,
                                error: str = None, db: Session = Depends(get_db)):
    """Linear redirects here after the owner authorizes. Exchange the code for a token,
    store it per workspace (encrypted), record the org, then bounce back to Settings."""
    front = settings.FRONTEND_BASE_URL.rstrip("/")
    if error or not code or not state:
        return RedirectResponse(f"{front}/settings?linear_error={error or 'missing_code'}")
    workspace_id = linear_install.verify_state(state)
    if not workspace_id:
        return RedirectResponse(f"{front}/settings?linear_error=bad_state")
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if ws is None:
        return RedirectResponse(f"{front}/settings?linear_error=workspace_missing")

    oc = linear_install.oauth_credentials()
    if not (oc["client_id"] and oc["client_secret"]):
        return RedirectResponse(f"{front}/settings?linear_error=oauth_not_configured")
    data = linear_api.exchange_oauth_code(
        code, client_id=oc["client_id"], client_secret=oc["client_secret"],
        redirect_uri=_oauth_redirect_uri(request))
    if data is None:
        return RedirectResponse(f"{front}/settings?linear_error=exchange_failed")

    token = data["access_token"]
    viewer = linear_api.get_viewer(token) or {}
    org = viewer.get("organization") or {}
    linear_install.store_connection(
        db, ws.id, access_token=token, refresh_token=data.get("refresh_token"),
        scope=data.get("scope"), expires_in=data.get("expires_in"), org=org)
    db.commit()
    return RedirectResponse(f"{front}/settings?linear_connected={ws.slug}")


@linear_webhook_router.post("/webhooks")
async def linear_webhook(request: Request, db: Session = Depends(get_db)):
    """Inbound Linear events (HMAC-verified). Fast-ack + enqueue; the worker applies the
    change with echo suppression + human-gated close. No-op unless sync is enabled and the
    signing org maps to a connected workspace."""
    raw = await request.body()
    secret = linear_install.webhook_secret()
    sig = request.headers.get("linear-signature")
    if not linear_api.verify_webhook_signature(secret, raw, sig):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="bad signature")
    if not settings.EXTERNAL_TRACKER_SYNC_ENABLED:
        return {"ok": True, "ignored": "sync disabled"}
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return {"ok": True, "ignored": "bad json"}
    org_id = payload.get("organizationId")
    if org_id and linear_install.resolve_workspace_by_org(db, org_id) is None:
        return {"ok": True, "ignored": "unknown org"}
    dispatch.apply_inbound("linear", payload)
    return {"ok": True}
