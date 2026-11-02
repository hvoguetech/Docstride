"""``Idempotency-Key`` for writes (docs/agent-readiness-plan.md, M4.3).

An agent that retries a write (network blip, timeout, crashed loop) must not create a second task,
comment or link. A POST / PUT / PATCH / DELETE carrying ``Idempotency-Key: <unique string>`` is
applied once per credential: the first response (if not a 5xx) is stored, and a retry with the same
key gets that response back with ``Idempotent-Replayed: true``. The same key on a different route →
422; a retry while the first is still running → 409. Keys are kept 24 hours.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

logger = logging.getLogger(__name__)

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
TTL = timedelta(hours=24)
MAX_BODY = 1_000_000
MAX_KEY = 200

# Session factory (SessionLocal by default; tests point it at their sandboxed session).
session_factory: Optional[Callable] = None


def _session():
    if session_factory is not None:
        return session_factory()
    from ..core.database import SessionLocal
    return SessionLocal()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def credential_hash(headers) -> Optional[str]:
    cred = headers.get("x-api-key") or headers.get("authorization")
    return hashlib.sha256(cred.encode("utf-8")).hexdigest() if cred else None


def prune(db) -> int:
    from ..models.orchestration import IdempotencyKey
    n = db.query(IdempotencyKey).filter(IdempotencyKey.created_at < _now() - TTL).delete(synchronize_session=False)
    db.commit()
    return n


async def middleware(request, call_next):
    """Starlette HTTP middleware — see module docstring."""
    from starlette.responses import JSONResponse, Response
    method = request.method.upper()
    key = request.headers.get("idempotency-key")
    if method not in WRITE_METHODS or not key:
        return await call_next(request)
    cred = credential_hash(request.headers)
    if cred is None:
        return await call_next(request)   # unauthenticated — the route will 401 anyway
    key = key.strip()
    if not key or len(key) > MAX_KEY:
        return JSONResponse({"detail": f"Idempotency-Key must be 1–{MAX_KEY} characters"}, status_code=422)
    path = request.url.path

    from sqlalchemy.exc import IntegrityError
    from ..models.orchestration import IdempotencyKey
    db = _session()
    try:
        row = db.get(IdempotencyKey, (cred, key))
        if row is not None and _aware(row.created_at) < _now() - TTL:
            db.delete(row)
            db.commit()
            row = None
        if row is not None:
            if row.method != method or row.path != path:
                return JSONResponse({"detail": "Idempotency-Key was already used for a different request"},
                                    status_code=422)
            if row.status != "done":
                return JSONResponse({"detail": "A request with this Idempotency-Key is still in progress"},
                                    status_code=409, headers={"Retry-After": "2"})
            return Response(content=row.response_body or b"", status_code=row.status_code or 200,
                            media_type=row.content_type or "application/json",
                            headers={"Idempotent-Replayed": "true"})
        try:
            db.add(IdempotencyKey(credential_hash=cred, key=key, method=method, path=path[:1024],
                                  status="processing", created_at=_now()))
            db.commit()
        except IntegrityError:   # a concurrent duplicate won the insert
            db.rollback()
            return JSONResponse({"detail": "A request with this Idempotency-Key is still in progress"},
                                status_code=409, headers={"Retry-After": "2"})

        try:
            response = await call_next(request)
        except Exception:
            _forget(db, cred, key)
            raise
        body = b""
        async for chunk in response.body_iterator:
            body += chunk if isinstance(chunk, bytes) else chunk.encode("utf-8")
        if response.status_code >= 500 or len(body) > MAX_BODY:
            _forget(db, cred, key)   # let the client retry a server failure
        else:
            row = db.get(IdempotencyKey, (cred, key))
            if row is not None:
                row.status, row.status_code = "done", response.status_code
                row.response_body = body.decode("utf-8", "replace")
                row.content_type = response.headers.get("content-type")
                db.commit()
        headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
        return Response(content=body, status_code=response.status_code, headers=headers,
                        media_type=response.media_type)
    finally:
        try:
            db.close()
        except Exception:
            pass


def _aware(dt):
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _forget(db, cred: str, key: str) -> None:
    from ..models.orchestration import IdempotencyKey
    try:
        row = db.get(IdempotencyKey, (cred, key))
        if row is not None:
            db.delete(row)
            db.commit()
    except Exception:  # pragma: no cover
        db.rollback()
