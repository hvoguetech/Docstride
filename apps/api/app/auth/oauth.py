"""Google ("Gmail") OAuth login + domain-based multi-tenancy.

One tenant = one workspace, keyed by the Google Workspace hosted-domain (`hd`)
claim. Consumer Google accounts (no business `hd`) are rejected. The first user
from a new domain auto-provisions the workspace and becomes its owner; later users
from the same domain auto-join as members. A successful login issues this app's own
JWT and redirects back to the web app.
"""

import logging
import re
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from jose import jwt
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..core.security import create_access_token, create_refresh_token
from ..models.user import User, normalize_email
from ..models.workspace import Workspace
from ..rbac.enforcer import assign_role, get_user_roles, seed_workspace_roles

logger = logging.getLogger(__name__)
router = APIRouter()

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
STATE_COOKIE = "g_oauth_state"

_jwks_cache = None


def _redirect_uri(request: Request) -> str:
    """The registered OAuth redirect URI (must match Google console + token exchange)."""
    if settings.GOOGLE_OAUTH_REDIRECT_URI:
        return settings.GOOGLE_OAUTH_REDIRECT_URI
    # Fallback: derive from the incoming request (dev convenience).
    return str(request.url_for("google_callback"))


def _cookie_secure() -> bool:
    uri = settings.GOOGLE_OAUTH_REDIRECT_URI or settings.FRONTEND_BASE_URL or ""
    return uri.startswith("https")


def _frontend(path: str, fragment: str = "", query: str = "") -> str:
    base = settings.FRONTEND_BASE_URL.rstrip("/")
    url = f"{base}{path}"
    if query:
        url += f"?{query}"
    if fragment:
        url += f"#{fragment}"
    return url


def _get_google_jwks(force: bool = False) -> dict:
    global _jwks_cache
    if _jwks_cache is None or force:
        _jwks_cache = httpx.get(GOOGLE_JWKS_URL, timeout=10).json()
    return _jwks_cache


def _verify_google_id_token(id_token: str) -> dict:
    """Verify the Google id_token signature + audience and return its claims."""
    for force in (False, True):  # refetch JWKS once on failure (key rotation)
        try:
            claims = jwt.decode(
                id_token,
                _get_google_jwks(force=force),
                algorithms=["RS256"],
                audience=settings.GOOGLE_CLIENT_ID,
                options={"verify_at_hash": False},
            )
            if claims.get("iss") not in GOOGLE_ISSUERS:
                raise ValueError(f"unexpected issuer {claims.get('iss')}")
            return claims
        except Exception:
            if force:
                raise
    raise ValueError("id_token verification failed")


def _slugify(value: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return s or "workspace"


def _unique_slug(db: Session, base: str) -> str:
    base = _slugify(base)[:90]
    slug, n = base, 1
    while db.query(Workspace).filter(Workspace.slug == slug).first() is not None:
        suffix = f"-{n}"
        slug = base[: 90 - len(suffix)] + suffix
        n += 1
    return slug


def _unique_username(db: Session, email: str) -> str:
    base = re.sub(r"[^a-zA-Z0-9_]+", "", email.split("@")[0])[:16] or "user"
    name, n = base, 1
    while db.query(User).filter(User.username == name).first() is not None:
        suffix = str(n)
        name = base[: 20 - len(suffix)] + suffix
        n += 1
    return name


def _get_or_create_user(db: Session, *, google_id: str, email: str,
                        name: str = None, picture: str = None) -> User:
    email = normalize_email(email)
    user = db.query(User).filter(User.google_id == google_id).first()
    if user:
        if picture and not user.avatar_url:
            user.avatar_url = picture
        return user
    # Link an existing password account with the same email.
    user = db.query(User).filter(User.email == email).first()
    if user:
        user.google_id = google_id
        user.oauth_provider = "google"
        if picture and not user.avatar_url:
            user.avatar_url = picture
        return user
    # Create a fresh OAuth user (no password).
    user = User(
        username=_unique_username(db, email),
        email=email,
        password_hash=None,
        google_id=google_id,
        oauth_provider="google",
        avatar_url=picture,
        user_type="human",
    )
    db.add(user)
    db.flush()
    return user


def _provision_tenant(db: Session, user: User, domain: str) -> Workspace:
    """Resolve the one workspace for this domain, creating it (user=owner) if new,
    else auto-joining the user as a member. One tenant = one workspace."""
    ws = db.query(Workspace).filter(Workspace.domain == domain).first()
    if ws is None:
        ws = Workspace(
            name=domain,
            slug=_unique_slug(db, domain),
            domain=domain,
            owner_id=user.id,
            description=f"Tenant workspace for {domain}",
        )
        db.add(ws)
        db.flush()
        from ..services.phases import ensure_default_track
        ensure_default_track(db, ws.id)  # the default track (docs/agent-loop-plan.md)
        seed_workspace_roles(ws.slug)  # per-workspace editable role policies
        assign_role(user.username, "owner", ws.slug)  # first user from the domain = owner/admin
        try:  # seed the FGA humanness gate (best-effort; no-op while FGA is off)
            from ..rbac import fga
            fga.seed_workspace_human(ws.slug)
        except Exception:
            pass
    elif not get_user_roles(user.username, ws.slug):
        # Subsequent domain users auto-join as 'user' (the former 'member' tier).
        assign_role(user.username, "user", ws.slug)
    return ws


@router.get("/google/login")
async def google_login(request: Request):
    """Begin the Google OAuth flow — redirect the browser to Google's consent screen."""
    if not (settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET):
        return RedirectResponse(_frontend("/login", query="auth_error=not_configured"))
    state = secrets.token_urlsafe(24)
    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": _redirect_uri(request),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "access_type": "online",
        "prompt": "select_account",
        "include_granted_scopes": "true",
    }
    resp = RedirectResponse(f"{GOOGLE_AUTH_URL}?{urlencode(params)}")
    resp.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True,
                    secure=_cookie_secure(), samesite="lax")
    return resp


@router.get("/google/callback", name="google_callback")
async def google_callback(
    request: Request,
    code: str = Query(None),
    state: str = Query(None),
    error: str = Query(None),
    db: Session = Depends(get_db),
):
    """Google redirects here with an auth code. Exchange it, verify the user, enforce a
    business domain, provision the tenant, issue our JWT, and bounce back to the web app."""
    if error or not code:
        return RedirectResponse(_frontend("/login", query=f"auth_error={error or 'no_code'}"))

    # CSRF: the state must match the cookie set at /google/login.
    cookie_state = request.cookies.get(STATE_COOKIE)
    if not cookie_state or cookie_state != state:
        return RedirectResponse(_frontend("/login", query="auth_error=bad_state"))

    try:
        token_resp = httpx.post(GOOGLE_TOKEN_URL, data={
            "code": code,
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "redirect_uri": _redirect_uri(request),
            "grant_type": "authorization_code",
        }, timeout=15)
        token_resp.raise_for_status()
        id_token = token_resp.json().get("id_token")
        if not id_token:
            raise ValueError("no id_token in token response")
        claims = _verify_google_id_token(id_token)
    except Exception as e:
        logger.warning("google oauth exchange/verify failed: %s", e)
        return RedirectResponse(_frontend("/login", query="auth_error=exchange_failed"))

    email = (claims.get("email") or "").lower()
    hd = (claims.get("hd") or "").lower()
    email_verified = claims.get("email_verified")

    # Business-domain only: reject consumer Google accounts (no hd) and unverified emails.
    # All users (incl. support clients — who always have a business domain) sign in the
    # same way and get their own domain workspace; being a support client of ANOTHER
    # workspace is a separate relationship that doesn't affect this flow.
    if not email or not email_verified:
        return RedirectResponse(_frontend("/login", query="auth_error=email_unverified"))
    if not hd:
        return RedirectResponse(_frontend("/login", query="auth_error=consumer_account"))
    if "@" in email and email.split("@")[1] != hd:
        return RedirectResponse(_frontend("/login", query="auth_error=domain_mismatch"))

    user = _get_or_create_user(
        db, google_id=claims["sub"], email=email,
        name=claims.get("name"), picture=claims.get("picture"),
    )
    _provision_tenant(db, user, hd)
    db.commit()
    db.refresh(user)

    access = create_access_token(str(user.id))
    refresh = create_refresh_token(str(user.id))
    fragment = urlencode({"access_token": access, "refresh_token": refresh})
    return RedirectResponse(_frontend("/callback", fragment=fragment))
