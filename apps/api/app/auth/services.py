"""Authentication service layer."""

from typing import Optional
from sqlalchemy.orm import Session
from fastapi import HTTPException, status

from ..models import User
from ..models.user import normalize_email
from ..schemas.auth import UserCreate, UserLogin, TokenResponse, UserResponse
from ..core.security import (
    verify_password,
    get_password_hash,
    create_token_pair,
    verify_token
)


class AuthService:
    """Service class for authentication operations."""

    @staticmethod
    def register_user(db: Session, user_data: UserCreate) -> TokenResponse:
        """Register a new user."""
        # Check if email already exists
        existing_user = db.query(User).filter(User.email == normalize_email(user_data.email)).first()
        if existing_user:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email already registered"
            )

        # Check if username already exists
        existing_username = db.query(User).filter(User.username == user_data.username).first()
        if existing_username:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Username already taken"
            )

        # Create new user
        hashed_password = get_password_hash(user_data.password)
        new_user = User(
            username=user_data.username,
            email=user_data.email,
            password_hash=hashed_password
        )

        db.add(new_user)
        db.commit()
        db.refresh(new_user)

        # Generate tokens
        tokens = create_token_pair(str(new_user.id))

        return TokenResponse(
            access_token=tokens["access_token"],
            refresh_token=tokens["refresh_token"],
            user=UserResponse.from_orm(new_user)
        )

    @staticmethod
    def login_user(db: Session, login_data: UserLogin) -> TokenResponse:
        """Authenticate user and return tokens."""
        user = db.query(User).filter(User.email == normalize_email(login_data.email)).first()

        if not user or not verify_password(login_data.password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password"
            )

        # Generate tokens
        tokens = create_token_pair(str(user.id))

        return TokenResponse(
            access_token=tokens["access_token"],
            refresh_token=tokens["refresh_token"],
            user=UserResponse.from_orm(user)
        )

    @staticmethod
    def refresh_token(db: Session, refresh_token: str) -> TokenResponse:
        """Refresh access token using refresh token."""
        user_id = verify_token(refresh_token, token_type="refresh")
        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token"
            )

        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found"
            )

        # Generate new tokens
        tokens = create_token_pair(str(user.id))

        return TokenResponse(
            access_token=tokens["access_token"],
            refresh_token=tokens["refresh_token"],
            user=UserResponse.from_orm(user)
        )