"""Workspace GitHub App install: credential resolution, OAuth-style state, token minting.

One GitHub App per workspace (the workspace's own config if set, else the platform env).
The owner installs it; we keep a WorkspaceGitHubInstall (the installation_id we mint tokens
for). Installation tokens (~1h) are cached in-process keyed by installation_id so repeated
repo/PR reads don't re-mint on every request.

Mirrors services/slack_install.py.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.crypto import decrypt_secret
from ..models.github_integration import (
    WorkspaceGitHubConfig, WorkspaceGitHubInstall, WorkspaceGitHubOAuth,
)
from .connectors import github_api

logger = logging.getLogger(__name__)

_STATE_MAX_AGE = 600   # 10 min
_TOKEN_SKEW = 60       # re-mint this many seconds before expiry

# installation_id -> {"token": str, "expires": epoch_seconds}
_token_cache: dict[int, dict] = {}


def get_config(db: Session, workspace_id) -> Optional[WorkspaceGitHubConfig]:
    return (db.query(WorkspaceGitHubConfig)
            .filter(WorkspaceGitHubConfig.workspace_id == workspace_id).first())


def workspace_credentials(db: Session, workspace_id) -> dict:
    """Resolve a workspace's GitHub App creds: per-workspace config over env fallback.
    Returns {app_id, app_slug, client_id, client_secret, private_key, webhook_secret}
    (values may be None). The private key PEM may be stored \\n-escaped — unescape it."""
    cfg = get_config(db, workspace_id)
    app_id = (cfg.app_id if cfg and cfg.app_id else None) or settings.GITHUB_APP_ID
    app_slug = (cfg.app_slug if cfg and cfg.app_slug else None) or settings.GITHUB_APP_SLUG
    client_id = (cfg.client_id if cfg and cfg.client_id else None) or settings.GITHUB_APP_CLIENT_ID
    client_secret = (decrypt_secret(cfg.client_secret_enc) if cfg and cfg.client_secret_enc
                     else None) or settings.GITHUB_APP_CLIENT_SECRET
    private_key = (decrypt_secret(cfg.private_key_enc) if cfg and cfg.private_key_enc
                   else None) or settings.GITHUB_APP_PRIVATE_KEY
    webhook_secret = (decrypt_secret(cfg.webhook_secret_enc) if cfg and cfg.webhook_secret_enc
                      else None) or settings.GITHUB_APP_WEBHOOK_SECRET
    if private_key and "\\n" in private_key:
        private_key = private_key.replace("\\n", "\n")
    return {"app_id": app_id, "app_slug": app_slug, "client_id": client_id,
            "client_secret": client_secret, "private_key": private_key,
            "webhook_secret": webhook_secret}


def is_configured(db: Session, workspace_id) -> bool:
    """True when an app id, private key, and slug all resolve (workspace config or env)."""
    creds = workspace_credentials(db, workspace_id)
    return bool(creds["app_id"] and creds["private_key"] and creds["app_slug"])


def sign_state(workspace_id) -> str:
    """A tamper-proof install ``state`` carrying the workspace id (CSRF + binding)."""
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


def get_install(db: Session, workspace_id) -> Optional[WorkspaceGitHubInstall]:
    return (db.query(WorkspaceGitHubInstall)
            .filter(WorkspaceGitHubInstall.workspace_id == workspace_id).first())


def resolve_install_by_installation_id(db: Session, installation_id: int
                                       ) -> Optional[WorkspaceGitHubInstall]:
    if not installation_id:
        return None
    return (db.query(WorkspaceGitHubInstall)
            .filter(WorkspaceGitHubInstall.installation_id == installation_id).first())


def installation_token(db: Session, workspace_id) -> Optional[str]:
    """A live installation access token for the workspace's install (cached until ~expiry).
    Returns None when the workspace has no install or creds are missing."""
    install = get_install(db, workspace_id)
    if install is None:
        return None
    creds = workspace_credentials(db, workspace_id)
    if not (creds["app_id"] and creds["private_key"]):
        return None

    cached = _token_cache.get(install.installation_id)
    if cached and cached["expires"] - _TOKEN_SKEW > int(time.time()):
        return cached["token"]

    try:
        data = github_api.create_installation_token(
            install.installation_id, app_id=creds["app_id"], private_key=creds["private_key"])
    except Exception:  # e.g. a malformed/unparseable private key (jose JWSError) — fail soft.
        logger.exception("github installation token minting failed for workspace %s", workspace_id)
        return None
    if not data or not data.get("token"):
        return None
    # expires_at is ISO8601; fall back to now+3000s if it won't parse.
    expires = int(time.time()) + 3000
    exp_raw = data.get("expires_at")
    if exp_raw:
        try:
            from datetime import datetime
            expires = int(datetime.fromisoformat(exp_raw.replace("Z", "+00:00")).timestamp())
        except (ValueError, TypeError):
            pass
    _token_cache[install.installation_id] = {"token": data["token"], "expires": expires}
    return data["token"]


def invalidate_token(installation_id: int) -> None:
    _token_cache.pop(installation_id, None)


def webhook_secret_for_installation(db: Session, installation_id: int) -> Optional[str]:
    """The webhook secret to verify an inbound event for this installation — the installed
    workspace's resolved secret, else the platform env secret."""
    install = resolve_install_by_installation_id(db, installation_id)
    if install is None:
        return settings.GITHUB_APP_WEBHOOK_SECRET
    return workspace_credentials(db, install.workspace_id)["webhook_secret"]


def resolve_workspace_by_app_id(db: Session, app_id) -> Optional[str]:
    """The workspace that configured a GitHub App with this numeric ``app_id``.

    Used to route an ``installation`` webhook (which carries ``installation.app_id``) to
    the right workspace even before any install row exists. Returns None for the platform
    env App (no per-workspace config → workspace is ambiguous)."""
    if app_id is None:
        return None
    cfg = (db.query(WorkspaceGitHubConfig)
           .filter(WorkspaceGitHubConfig.app_id == str(app_id)).first())
    return cfg.workspace_id if cfg else None


def webhook_secret_for_event(db: Session, payload: dict) -> Optional[str]:
    """Resolve the verifying secret for an inbound webhook. Prefers an existing install
    row's workspace; else routes by ``installation.app_id`` (so a not-yet-bound
    ``installation`` event still verifies against the right workspace's secret); else the
    platform env secret."""
    inst = payload.get("installation") or {}
    installation_id = inst.get("id")
    row = resolve_install_by_installation_id(db, installation_id) if installation_id else None
    if row is not None:
        return workspace_credentials(db, row.workspace_id)["webhook_secret"]
    ws_id = resolve_workspace_by_app_id(db, inst.get("app_id"))
    if ws_id is not None:
        return workspace_credentials(db, ws_id)["webhook_secret"]
    return settings.GITHUB_APP_WEBHOOK_SECRET


def bind_install(db: Session, workspace_id, installation_id: int, info: dict,
                 installed_by_id=None) -> WorkspaceGitHubInstall:
    """Upsert the WorkspaceGitHubInstall for a workspace from an installation object
    (GitHub's installation payload, from the setup callback or the ``installation``
    webhook). ``info`` carries account/target_type/repository_selection."""
    account = info.get("account") or {}
    install = get_install(db, workspace_id)
    if install is None:
        install = WorkspaceGitHubInstall(workspace_id=workspace_id)
        db.add(install)
    invalidate_token(installation_id)
    install.installation_id = installation_id
    install.account_login = account.get("login")
    install.account_type = account.get("type")
    install.account_id = account.get("id")
    install.target_type = info.get("target_type")
    install.repository_selection = info.get("repository_selection")
    install.raw = {k: v for k, v in info.items() if k != "account"} or None
    if installed_by_id is not None:
        install.installed_by_id = installed_by_id
    db.flush()
    return install


def unbind_install(db: Session, installation_id: int) -> bool:
    """Remove the install row for an installation (the ``installation.deleted`` event).
    Returns True if a row was removed."""
    row = resolve_install_by_installation_id(db, installation_id)
    if row is None:
        return False
    invalidate_token(installation_id)
    db.delete(row)
    return True


def bind_installation_stateless(db: Session, installation_id: int) -> Optional[str]:
    """Bind an installation to its owning workspace WITHOUT a signed state, by finding the
    configured App that owns it: for each workspace App config, ask GitHub for the
    installation using that App's creds — only the owning App authenticates and returns it.

    Powers the stateless setup-callback path (installing/reconfiguring directly on GitHub).
    Returns the bound workspace id, or None if none owns it. Already-bound → returns as-is."""
    if not installation_id:
        return None
    existing = resolve_install_by_installation_id(db, installation_id)
    if existing is not None:
        return existing.workspace_id
    configs = (db.query(WorkspaceGitHubConfig)
               .filter(WorkspaceGitHubConfig.app_id.isnot(None)).all())
    for cfg in configs:
        creds = workspace_credentials(db, cfg.workspace_id)
        if not (creds["app_id"] and creds["private_key"]):
            continue
        try:
            info = github_api.get_installation(installation_id, app_id=creds["app_id"],
                                               private_key=creds["private_key"])
        except Exception:  # wrong app → 404/error; try the next
            info = None
        if info and str(info.get("app_id") or creds["app_id"]) == str(creds["app_id"]):
            bind_install(db, cfg.workspace_id, installation_id, info)
            return cfg.workspace_id
    return None


# ── OAuth App ("Connect with GitHub") ───────────────────────────────────────

def oauth_credentials() -> dict:
    """Platform OAuth App creds (env only — OAuth has no per-workspace config)."""
    return {"client_id": settings.GITHUB_OAUTH_CLIENT_ID,
            "client_secret": settings.GITHUB_OAUTH_CLIENT_SECRET,
            "scopes": settings.GITHUB_OAUTH_SCOPES}


def oauth_configured() -> bool:
    creds = oauth_credentials()
    return bool(creds["client_id"] and creds["client_secret"])


def get_oauth(db: Session, workspace_id) -> Optional[WorkspaceGitHubOAuth]:
    return (db.query(WorkspaceGitHubOAuth)
            .filter(WorkspaceGitHubOAuth.workspace_id == workspace_id).first())


def oauth_token(db: Session, workspace_id) -> Optional[str]:
    row = get_oauth(db, workspace_id)
    return decrypt_secret(row.access_token_enc) if row and row.access_token_enc else None


def workspace_token(db: Session, workspace_id) -> Optional[tuple[str, str]]:
    """The active GitHub token for a workspace as ``(token, kind)`` — an App installation
    token if installed, else an OAuth user token, else None. ``kind`` is 'app' | 'oauth'
    and tells callers which repo-listing endpoint to use."""
    if get_install(db, workspace_id) is not None:
        tok = installation_token(db, workspace_id)
        if tok:
            return tok, "app"
    tok = oauth_token(db, workspace_id)
    if tok:
        return tok, "oauth"
    return None


def workspace_connected(db: Session, workspace_id) -> bool:
    """True if the workspace has a GitHub connection on file (App install or OAuth).
    A cheap existence check — does NOT mint a token (use for status/UI gating)."""
    return get_install(db, workspace_id) is not None or get_oauth(db, workspace_id) is not None
