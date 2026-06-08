"""Authentication routes."""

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