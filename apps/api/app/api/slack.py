"""Slack app install (OAuth) + channel listing for the support console.

One platform Slack app ("Add to Slack"): a workspace owner installs OUR bot into
their Slack workspace. We store a per-workspace bot token and let the owner map one
channel per client (the bot reads that channel → tickets). Inbound message events
arrive at the single app-level endpoint in api/support.py (routed by team+channel).

* ``slack_ws_router``   → /workspaces/{slug}/slack   (owner-authed: status, install, channels)
* ``slack_oauth_router``→ /slack/oauth/callback       (Slack redirect; no user auth)
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.crypto import encrypt_secret
from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..models.user import User
from ..models.workspace import Workspace
from ..models.support import WorkspaceSlackInstall, WorkspaceSlackConfig
from ..schemas.support import (
    SlackInstallStatus, SlackChannel, SlackCredentialsUpdate, SlackCredentialsStatus,
)
from ..services import slack_install
from ..services.connectors import slack_api

logger = logging.getLogger(__name__)

slack_ws_router = APIRouter()
slack_oauth_router = APIRouter()


def _ws_owner_or_403(slug: str, db: Session, current_user: User) -> Workspace:
    ws = db.query(Workspace).filter(Workspace.slug == slug).first()
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    if ws.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the workspace owner can manage Slack")
    return ws


def _redirect_uri(request: Request) -> str:
    return settings.SLACK_OAUTH_REDIRECT_URI or str(request.url_for("slack_oauth_callback"))


@slack_ws_router.get("", response_model=SlackInstallStatus)
async def slack_status(slug: str, request: Request, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user)):
    """Install state + an "Add to Slack" URL (owner only). Uses the workspace's own
    Slack credentials if configured, else the platform env."""
    ws = _ws_owner_or_403(slug, db, current_user)
    install = slack_install.get_install(db, ws.id)
    creds = slack_install.workspace_credentials(db, ws.id)
    configured = bool(creds["client_id"] and creds["client_secret"])
    authorize_url = None
    if configured:
        state = slack_install.sign_state(ws.id)
        authorize_url = slack_api.authorize_url(
            client_id=creds["client_id"], redirect_uri=_redirect_uri(request), state=state)
    return SlackInstallStatus(
        configured=configured,
        connected=install is not None,
        team_id=install.team_id if install else None,
        team_name=install.team_name if install else None,
        bot_user_id=install.bot_user_id if install else None,
        authorize_url=authorize_url,
    )


@slack_ws_router.get("/credentials", response_model=SlackCredentialsStatus)
async def get_slack_credentials(slug: str, db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user)):
    """The workspace's Slack app credential state (owner only; secrets never returned)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    cfg = slack_install.get_config(db, ws.id)
    return SlackCredentialsStatus(
        client_id=cfg.client_id if cfg else None,
        has_client_secret=bool(cfg and cfg.client_secret_enc),
        has_signing_secret=bool(cfg and cfg.signing_secret_enc),
        using_workspace_config=bool(cfg and (cfg.client_id or cfg.client_secret_enc
                                             or cfg.signing_secret_enc)),
    )


@slack_ws_router.put("/credentials", response_model=SlackCredentialsStatus)
async def set_slack_credentials(slug: str, data: SlackCredentialsUpdate,
                                db: Session = Depends(get_db),
                                current_user: User = Depends(get_current_user)):
    """Set this workspace's own Slack app credentials (owner only). Each field: None
    keeps the current value; empty string clears it (falls back to platform env)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    cfg = slack_install.get_config(db, ws.id)
    if cfg is None:
        cfg = WorkspaceSlackConfig(workspace_id=ws.id)
        db.add(cfg)
    if data.client_id is not None:
        cfg.client_id = data.client_id.strip() or None
    if data.client_secret is not None:
        cfg.client_secret_enc = encrypt_secret(data.client_secret) if data.client_secret.strip() else None
    if data.signing_secret is not None:
        cfg.signing_secret_enc = encrypt_secret(data.signing_secret) if data.signing_secret.strip() else None
    db.commit()
    db.refresh(cfg)
    return SlackCredentialsStatus(
        client_id=cfg.client_id,
        has_client_secret=bool(cfg.client_secret_enc),
        has_signing_secret=bool(cfg.signing_secret_enc),
        using_workspace_config=bool(cfg.client_id or cfg.client_secret_enc or cfg.signing_secret_enc),
    )


@slack_ws_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def slack_uninstall(slug: str, db: Session = Depends(get_db),
                          current_user: User = Depends(get_current_user)):
    """Disconnect Slack for this workspace (drops the stored bot token)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    install = slack_install.get_install(db, ws.id)
    if install:
        db.delete(install)
        db.commit()


@slack_ws_router.get("/channels", response_model=list[SlackChannel])
async def slack_channels(slug: str, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """List the bot's visible channels for the client↔channel picker (owner only)."""
    ws = _ws_owner_or_403(slug, db, current_user)
    install = slack_install.get_install(db, ws.id)
    if install is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Slack is not connected for this workspace")
    token = slack_install.bot_token(install)
    if not token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No bot token on file")
    return [SlackChannel(**c) for c in slack_api.list_channels(token)]


@slack_oauth_router.get("/oauth/callback", name="slack_oauth_callback")
async def slack_oauth_callback(request: Request, code: str = None, state: str = None,
                               error: str = None, db: Session = Depends(get_db)):
    """Slack redirects here after the owner authorizes. Exchanges the code, upserts the
    per-workspace install, then bounces back to the frontend Settings page."""
    front = settings.FRONTEND_BASE_URL.rstrip("/")
    if error or not code or not state:
        return RedirectResponse(f"{front}/settings?slack_error={error or 'missing_code'}")
    workspace_id = slack_install.verify_state(state)
    if not workspace_id:
        return RedirectResponse(f"{front}/settings?slack_error=bad_state")
    ws = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if ws is None:
        return RedirectResponse(f"{front}/settings?slack_error=workspace_missing")

    creds = slack_install.workspace_credentials(db, ws.id)
    if not (creds["client_id"] and creds["client_secret"]):
        return RedirectResponse(f"{front}/settings?slack_error=not_configured")
    data = slack_api.exchange_code(code, _redirect_uri(request),
                                   client_id=creds["client_id"], client_secret=creds["client_secret"])
    if data is None:
        return RedirectResponse(f"{front}/settings?slack_error=exchange_failed")

    team = data.get("team") or {}
    bot_token = data.get("access_token")            # bot token (token_type=bot)
    if not bot_token:
        return RedirectResponse(f"{front}/settings?slack_error=no_token")
    safe_raw = {k: v for k, v in data.items() if k not in ("access_token",)}

    install = slack_install.get_install(db, ws.id)
    if install is None:
        install = WorkspaceSlackInstall(workspace_id=ws.id)
        db.add(install)
    install.team_id = team.get("id")
    install.team_name = team.get("name")
    install.bot_user_id = data.get("bot_user_id")
    install.bot_token_enc = encrypt_secret(bot_token)
    install.authed_user_id = (data.get("authed_user") or {}).get("id")
    install.scope = data.get("scope")
    install.installed_by_id = None
    install.raw = safe_raw
    db.commit()
    return RedirectResponse(f"{front}/settings?slack_connected={ws.slug}")
