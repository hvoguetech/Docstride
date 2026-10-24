"""Authentication middleware and dependencies."""

from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import Depends, HTTPException, Header, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.security import verify_token, hash_api_key, API_KEY_PREFIX
from ..models import ApiKey, Repository, User, Workspace

# HTTP Bearer token scheme
security = HTTPBearer(auto_error=False)

# How stale ApiKey.last_used_at may get before a request refreshes it.
_LAST_USED_RESOLUTION = timedelta(minutes=5)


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

    user.api_key_id = None
    user.api_key_repository_id = None
    return user


def _authenticate_api_key(key: str, request: Request, db: Session) -> User:
    """Resolve a gpc_ key to its user — the user's default key or a row in ``api_keys``.

    Sets two per-request attributes on the returned user that the access helpers read:
    ``api_key_id`` and ``api_key_repository_id`` (the project a scoped key is limited to,
    else ``None``). A scoped key is also held to its project at the route level here:
    ``/repos/{owner}/{repo}/…`` must be that project, and ``/workspaces/{slug}/…`` must be its
    workspace and read-only. ``ensure_repo_access`` enforces the same scope for routes that
    address a project by id, so a scoped key never reaches more than its one project.
    """
    digest = hash_api_key(key)
    user = db.query(User).filter(User.api_key == digest).first()
    if user:
        user.api_key_id = None
        user.api_key_repository_id = None
        return user

    row = db.query(ApiKey).filter(ApiKey.key_hash == digest, ApiKey.revoked_at.is_(None)).first()
    now = datetime.now(timezone.utc)
    if row is None or (row.expires_at is not None and row.expires_at <= now):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")
    user = db.query(User).filter(User.id == row.user_id).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")

    if row.repository_id is not None:
        _enforce_key_scope(request, row.repository_id, db)

    # Throttled so a busy agent doesn't write on every call.
    if row.last_used_at is None or now - row.last_used_at > _LAST_USED_RESOLUTION:
        row.last_used_at = now
        db.commit()

    user.api_key_id = row.id
    user.api_key_repository_id = row.repository_id
    return user


def _enforce_key_scope(request: Request, repository_id, db: Session) -> None:
    """403 unless the request path stays within the scoped key's project (see above)."""
    params = request.path_params or {}
    owner, repo, slug = params.get("owner"), params.get("repo"), params.get("slug")
    if not (owner and repo) and not slug:
        return  # not addressed by path — ensure_repo_access / list helpers apply the scope

    scoped = (
        db.query(Repository, User.username)
        .join(User, Repository.owner_id == User.id)
        .filter(Repository.id == repository_id)
        .first()
    )
    if scoped is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")
    repository, owner_username = scoped

    if owner and repo and (owner != owner_username or repo != repository.name):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="This API key is scoped to a different project")
    if slug and not (owner and repo):
        ws = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
        if ws is None or ws.slug != slug:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="This API key is scoped to a project in a different workspace")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="A project-scoped API key has read-only access to its workspace")


def get_current_user_or_api_key(
    request: Request,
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
        return _authenticate_api_key(x_api_key, request, db)
    if token and token.credentials.startswith(API_KEY_PREFIX):
        return _authenticate_api_key(token.credentials, request, db)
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