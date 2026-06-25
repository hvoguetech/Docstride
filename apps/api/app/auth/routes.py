"""Authentication routes."""

import secrets
from typing import Optional

from fastapi import APIRouter, Depends, Request, HTTPException, status
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user
from ..middleware.rate_limit import limiter, get_rate_limit_string
from ..schemas.auth import (
    UserCreate,
    UserLogin,
    UserResponse,
    TokenResponse,
    RefreshTokenRequest
)
from .services import AuthService

router = APIRouter()


@router.post("/register", response_model=TokenResponse)
@limiter.limit(get_rate_limit_string(authenticated=False))
async def register(
    request: Request,
    user_data: UserCreate,
    db: Session = Depends(get_db)
):
    """Register a new user."""
    return AuthService.register_user(db, user_data)


@router.post("/login", response_model=TokenResponse)
@limiter.limit(get_rate_limit_string(authenticated=False))
async def login(
    request: Request,
    login_data: UserLogin,
    db: Session = Depends(get_db)
):
    """Login user and return tokens."""
    return AuthService.login_user(db, login_data)


@router.post("/refresh", response_model=TokenResponse)
@limiter.limit(get_rate_limit_string(authenticated=False))
async def refresh_token(
    request: Request,
    token_data: RefreshTokenRequest,
    db: Session = Depends(get_db)
):
    """Refresh access token."""
    return AuthService.refresh_token(db, token_data.refresh_token)


@router.get("/me", response_model=UserResponse)
@limiter.limit(get_rate_limit_string(authenticated=True))
async def get_current_user_info(
    request: Request,
    current_user = Depends(get_current_user)
):
    """Get current user information."""
    return current_user


@router.post("/logout")
@limiter.limit(get_rate_limit_string(authenticated=True))
async def logout(
    request: Request,
    current_user = Depends(get_current_user)
):
    """Logout user (client should discard tokens)."""
    # In a production app, you might want to blacklist the tokens
    # For now, we'll just return success and let the client handle token removal
    return {"message": "Successfully logged out"}


# ── Agent API key (for MCP / agent access) ──────────────────────────────────
# User-scoped key (not repo-scoped) so it can be managed from Settings. Used by agents
# as the X-API-Key header (and as GPM_API_KEY for the MCP server). Stored on User.api_key.


def _key_hint(key: Optional[str]) -> Optional[str]:
    """A non-secret display hint for an existing key (never the full value)."""
    if not key:
        return None
    return f"gpc_…{key[-4:]}" if len(key) >= 4 else "gpc_…"


@router.get("/api-key")
@limiter.limit(get_rate_limit_string(authenticated=True))
async def get_api_key_status(
    request: Request,
    current_user = Depends(get_current_user),
):
    """Whether the current user has an agent API key, plus a masked hint. Never returns the key."""
    return {"has_key": bool(current_user.api_key), "hint": _key_hint(current_user.api_key)}


@router.post("/api-key")
@limiter.limit(get_rate_limit_string(authenticated=True))
async def generate_user_api_key(
    request: Request,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    """Generate (or rotate) the current user's agent API key. The full key is returned ONCE —
    the UI must tell the user to copy it now, since only a masked hint is available afterwards."""
    key = f"gpc_{secrets.token_urlsafe(32)}"
    current_user.api_key = key
    db.commit()
    return {"api_key": key, "hint": _key_hint(key)}


@router.delete("/api-key")
@limiter.limit(get_rate_limit_string(authenticated=True))
async def revoke_user_api_key(
    request: Request,
    db: Session = Depends(get_db),
    current_user = Depends(get_current_user),
):
    """Revoke the current user's agent API key (existing agents/MCP using it stop working)."""
    current_user.api_key = None
    db.commit()
    return {"has_key": False, "hint": None}