"""Authentication middleware and dependencies."""

from typing import Optional
from fastapi import Depends, HTTPException, Header, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.security import verify_token, hash_api_key, API_KEY_PREFIX
from ..models import User

# HTTP Bearer token scheme
security = HTTPBearer(auto_error=False)


def get_current_user(
    token: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db)
) -> User:
    """Get current authenticated user (required)."""
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = verify_token(token.credentials, token_type="access")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    return user


def get_current_user_or_api_key(
    token: Optional[HTTPAuthorizationCredentials] = Depends(security),
    x_api_key: Optional[str] = Header(None),
    db: Session = Depends(get_db)
) -> User:
    """Authenticate via JWT token OR API key.

    The API key may arrive either in the ``X-API-Key`` header or as a bearer token
    (``Authorization: Bearer gpc_…``) — the telemetry hooks send it as a bearer, and
    ``gpc_`` keys are never valid JWTs, so we can disambiguate on the prefix.
    """
    if x_api_key:
        user = db.query(User).filter(User.api_key == hash_api_key(x_api_key)).first()
        if user:
            return user
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
        )
    if token and token.credentials.startswith(API_KEY_PREFIX):
        user = db.query(User).filter(User.api_key == hash_api_key(token.credentials)).first()
        if user:
            return user
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
        )
    return get_current_user(token, db)


def get_current_user_optional(
    token: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db)
) -> Optional[User]:
    """Get current authenticated user (optional)."""
    if not token:
        return None

    user_id = verify_token(token.credentials, token_type="access")
    if not user_id:
        return None

    user = db.query(User).filter(User.id == user_id).first()
    return user