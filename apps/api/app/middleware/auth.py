"""Authentication middleware and dependencies."""

import logging
from typing import Optional
from fastapi import Depends, HTTPException, Header, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.security import verify_token, hash_api_key, API_KEY_PREFIX
from ..core.actors import mark_via_api_key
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
    request: Request,
    token: Optional[HTTPAuthorizationCredentials] = Depends(security),
    x_api_key: Optional[str] = Header(None),
    db: Session = Depends(get_db)
) -> User:
    """Authenticate via JWT token OR API key.

    The API key may arrive either in the ``X-API-Key`` header or as a bearer token
    (``Authorization: Bearer gpc_…``) — the telemetry hooks send it as a bearer, and
    ``gpc_`` keys are never valid JWTs, so we can disambiguate on the prefix.

    Scoped-agent-key enforcement (increment 1) runs here — the single choke point every
    agent-callable endpoint shares. It is a no-op unless the resolved principal is a *bound*
    agent key; humans and legacy/unbound agent keys are unaffected.
    """
    if x_api_key:
        user = db.query(User).filter(User.api_key == hash_api_key(x_api_key)).first()
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")
        mark_via_api_key(user)
    elif token and token.credentials.startswith(API_KEY_PREFIX):
        user = db.query(User).filter(User.api_key == hash_api_key(token.credentials)).first()
        if not user:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")
        mark_via_api_key(user)
    else:
        user = get_current_user(token, db)

    if x_api_key or (token and token.credentials.startswith(API_KEY_PREFIX)):
        _guard_key(request, db, user)
    _enforce_agent_scope(request, db, user)
    return user


def _guard_key(request: Request, db: Session, user: User) -> None:
    """Key lifetime, retirement and rate limits for an API-key request (services/key_guard)."""
    from ..services import key_guard
    key_guard.check_key(db, user, request)
    route = (getattr(request, "scope", None) or {}).get("route")
    key_guard.rate_limit(user, getattr(request, "method", "GET"), getattr(route, "path", None) or request.url.path)


logger = logging.getLogger(__name__)


def _resolve_target_scope(db: Session, path_params: dict):
    """Best-effort ``(workspace_id, repository_id)`` target of the request, from ``{owner}/{repo}``
    or ``{slug}`` path params — for the bound-agent tenant + repo scope checks. Either may be None."""
    from ..models.repository import Repository
    from ..models.workspace import Workspace

    owner, repo = path_params.get("owner"), path_params.get("repo")
    if owner and repo:
        row = (
            db.query(Repository.id, Repository.workspace_id)
            .join(User, Repository.owner_id == User.id)
            .filter(User.username == owner, Repository.name == repo)
            .first()
        )
        return (row[1], row[0]) if row else (None, None)
    slug = path_params.get("slug")
    if slug:
        ws = db.query(Workspace.id).filter(Workspace.slug == slug).first()
        return (ws[0] if ws else None, None)
    return (None, None)


def _enforce_agent_scope(request: Request, db: Session, user: User) -> None:
    """Run scoped-agent-key enforcement for a bound agent (no-op otherwise). Never raises except a
    deliberate 403 from the enforcer; any unexpected error fails open (logged) so auth can't break."""
    try:
        from ..services import agent_authz
        if not agent_authz.is_bound_agent(user):
            return
        route = request.scope.get("route")
        route_path = getattr(route, "path", None) or request.url.path
        target_ws, target_repo = _resolve_target_scope(db, request.path_params or {})
        agent_authz.enforce(db, user, request.method, route_path,
                            target_workspace_id=target_ws, target_repository_id=target_repo)
    except HTTPException:
        raise
    except Exception:  # pragma: no cover - exercised via test monkeypatch
        # Reads fail open (enforcement must never take auth down); WRITES fail closed — an agent
        # must not get an unchecked write because the checker broke (agent-readiness M3.3).
        logger.exception("agent scope enforcement failed")
        if request.method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
            raise HTTPException(status_code=503, detail="Agent permission check unavailable — retry shortly")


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