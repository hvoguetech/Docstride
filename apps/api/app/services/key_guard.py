"""API-key lifetime, retirement and rate limits (docs/agent-readiness-plan.md, M3).

Runs on every request authenticated with a ``gpc_`` key (middleware.auth):

* ``check_key`` — refuses an expired key (M3.1) and, after ``UNBOUND_AGENT_KEYS_CUTOFF``, an unbound
  legacy agent key (M3.4); before the cutoff an unbound key gets a ``Deprecation`` header. Records
  when the key was last used (at most once every few minutes).
* ``rate_limit`` — fixed-window limits per key (every request) and per key + governed write tool
  (M3.3). Counters live in Redis so every API instance shares them; if Redis is unreachable the
  limiter falls back to per-process counters rather than failing requests.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status

from ..core.config import settings

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 60
_LAST_USED_EVERY = timedelta(minutes=5)
_local: dict[str, tuple[float, int]] = {}
_redis = None
_redis_down_until = 0.0


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def unbound_cutoff() -> Optional[datetime]:
    raw = (settings.UNBOUND_AGENT_KEYS_CUTOFF or "").strip()
    if not raw:
        return None
    try:
        d = datetime.fromisoformat(raw)
    except ValueError:
        logger.warning("UNBOUND_AGENT_KEYS_CUTOFF=%r is not an ISO date; ignoring", raw)
        return None
    return _aware(d)


def is_unbound_agent_key(user) -> bool:
    """An agent account whose key isn't bound to an agent definition + workspace — legacy full access."""
    from ..core.actors import is_agent_account
    return is_agent_account(user) and not (getattr(user, "agent_definition_key", None)
                                           and getattr(user, "agent_workspace_id", None))


def check_key(db, user, request=None) -> None:
    """401 for an expired key or a retired unbound agent key; flags deprecation; records last use."""
    now = _now()
    exp = _aware(getattr(user, "api_key_expires_at", None))
    if exp is not None and exp <= now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail=f"API key expired on {exp.date().isoformat()} — ask a workspace admin to rotate it")
    if is_unbound_agent_key(user):
        cutoff = unbound_cutoff()
        if cutoff is not None and cutoff <= now:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=(
                "This agent key isn't scoped to an agent and workspace, and unscoped keys were retired on "
                f"{cutoff.date().isoformat()} — mint a scoped key (Settings › Agents › Mint key)"))
        if request is not None and hasattr(request, "state"):
            # Header-safe ASCII only (HTTP headers are latin-1).
            request.state.key_deprecation = (
                f"unscoped agent key - retired on {cutoff.date().isoformat()}" if cutoff
                else "unscoped agent key - mint a scoped key (Settings > Agents)")
    last = _aware(getattr(user, "api_key_last_used_at", None))
    if last is None or now - last >= _LAST_USED_EVERY:
        try:
            from ..models.user import User
            db.query(User).filter(User.id == user.id).update({User.api_key_last_used_at: now},
                                                            synchronize_session=False)
            user.api_key_last_used_at = now
            db.commit()
        except Exception:  # pragma: no cover - bookkeeping never fails auth
            db.rollback()


# ── rate limits ─────────────────────────────────────────────────────────────────


def _redis_client():
    global _redis, _redis_down_until
    if time.time() < _redis_down_until:
        return None
    if _redis is None:
        try:
            import redis
            _redis = redis.Redis.from_url(settings.REDIS_URL, socket_timeout=0.3, socket_connect_timeout=0.3)
        except Exception:
            _redis_down_until = time.time() + 30
            return None
    return _redis


def _hit(key: str) -> tuple[int, int]:
    """Count one request in the current window → (count, seconds until the window resets)."""
    global _redis_down_until
    window = int(time.time() // WINDOW_SECONDS)
    reset = WINDOW_SECONDS - int(time.time() % WINDOW_SECONDS)
    r = _redis_client()
    if r is not None:
        try:
            k = f"rl:{key}:{window}"
            pipe = r.pipeline()
            pipe.incr(k)
            pipe.expire(k, WINDOW_SECONDS + 5)
            count = int(pipe.execute()[0])
            return count, reset
        except Exception:
            _redis_down_until = time.time() + 30   # don't retry Redis on every request while it's down
    if len(_local) > 20000:
        _local.clear()
    start, count = _local.get(key, (window, 0))
    if start != window:
        start, count = window, 0
    count += 1
    _local[key] = (start, count)
    return count, reset


def rate_limit(user, method: str, route_path: str) -> None:
    """429 (with Retry-After) when a key exceeds its per-minute budget, or its budget for one write tool."""
    path = route_path or ""
    # Telemetry capture (Claude hooks) and run heartbeats are high-volume plumbing, not agent actions —
    # never throttle them, or a busy session silently loses its trace.
    if path.startswith("/api/v1/telemetry") or path.startswith("/api/v1/runs/"):
        return
    who = str(getattr(user, "id", "anon"))
    per_key = settings.AGENT_KEY_RATE_LIMIT_RPM
    if per_key:
        count, reset = _hit(f"key:{who}")
        if count > per_key:
            _deny(reset, f"rate limit: {per_key} requests/minute per API key")
    per_tool = settings.AGENT_TOOL_WRITE_RPM
    if per_tool and (method or "").upper() in ("POST", "PUT", "PATCH", "DELETE"):
        from . import ros_tools
        tool = ros_tools.resolve_tool(method.upper(), route_path or "")
        if tool:
            count, reset = _hit(f"tool:{who}:{tool}")
            if count > per_tool:
                _deny(reset, f"rate limit: {per_tool} {tool} calls/minute per API key")


def _deny(reset: int, msg: str) -> None:
    raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=f"{msg} — retry in {reset}s", headers={"Retry-After": str(max(1, reset))})


def reset_local_counters() -> None:
    """Tests: clear in-process counters."""
    _local.clear()
