"""Security utilities for authentication and authorization."""

from datetime import datetime, timedelta
from typing import Any, Union, Optional
import uuid

from jose import jwt, JWTError
from passlib.context import CryptContext
from fastapi import HTTPException, status
from .config import settings

# Password hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash."""
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    """Hash a password."""
    return pwd_context.hash(password)


def create_access_token(subject: Union[str, Any], expires_delta: timedelta = None) -> str:
    """Create a JWT access token."""
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )

    to_encode = {"exp": expire, "sub": str(subject), "type": "access"}
    encoded_jwt = jwt.encode(
        to_encode,
        settings.JWT_SECRET,
        algorithm="HS256"
    )
    return encoded_jwt


def create_collab_token(
    user_id: Union[str, Any],
    *,
    doc_id: Union[str, Any],
    name: str,
    role: str = "editor",
    expires_minutes: int = 120,
) -> str:
    """Mint a short-lived token a browser uses to authenticate to the Hocuspocus websocket service
    (atlas #602, real-time co-editing). Signed with the same ``JWT_SECRET`` (the Hocuspocus server
    verifies HS256 with it), but a distinct ``type="collab"`` claim — so ``verify_token`` (which
    enforces the type) can never accept it as an access/refresh token even on the shared secret. The
    ``doc`` claim pins it to one document; ``role`` conveys edit vs read."""
    expire = datetime.utcnow() + timedelta(minutes=expires_minutes)
    to_encode = {
        "exp": expire,
        "sub": str(user_id),
        "type": "collab",
        "doc": str(doc_id),
        "name": name,
        "role": role,
    }
    return jwt.encode(to_encode, settings.JWT_SECRET, algorithm="HS256")


def create_refresh_token(subject: Union[str, Any]) -> str:
    """Create a JWT refresh token."""
    expire = datetime.utcnow() + timedelta(
        minutes=settings.REFRESH_TOKEN_EXPIRE_MINUTES
    )

    to_encode = {
        "exp": expire,
        "sub": str(subject),
        "type": "refresh",
        "jti": str(uuid.uuid4())  # Unique token ID for revocation
    }
    encoded_jwt = jwt.encode(
        to_encode,
        settings.JWT_REFRESH_SECRET,
        algorithm="HS256"
    )
    return encoded_jwt


def verify_token(token: str, token_type: str = "access") -> Optional[str]:
    """Verify and decode a JWT token."""
    try:
        secret = settings.JWT_SECRET if token_type == "access" else settings.JWT_REFRESH_SECRET
        payload = jwt.decode(token, secret, algorithms=["HS256"])

        # Check token type
        if payload.get("type") != token_type:
            return None

        subject: str = payload.get("sub")
        if subject is None:
            return None

        return subject

    except JWTError:
        return None


def create_token_pair(user_id: str) -> dict:
    """Create both access and refresh tokens for a user."""
    access_token = create_access_token(subject=user_id)
    refresh_token = create_refresh_token(subject=user_id)

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer"
    }