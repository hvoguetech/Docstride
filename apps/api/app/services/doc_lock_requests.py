"""Ephemeral per-document "request to edit" signals for the lock hand-off UX (atlas #601).

Redis-backed with a short TTL, exactly like ``doc_presence``: when someone wants the edit lock a peer
currently holds, they post a request; the holder sees the pending list on the lock endpoint and can
hand the lock off (or release it). No DB — a request is a transient live-collaboration signal.
Fail-safe: any Redis hiccup degrades to "no pending requests" rather than erroring a doc view.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)

TTL_SECONDS = 600  # a request older than ten minutes is considered abandoned
_KEY_TTL = 3600     # the whole key self-expires after an hour of no activity

_client = None
_broken = False


def _redis():
    """Lazy sync Redis client, or None when unavailable (→ no pending requests, never an error)."""
    global _client, _broken
    if _broken:
        return None
    if _client is None:
        try:
            import redis
            _client = redis.Redis.from_url(settings.REDIS_URL, socket_timeout=2)
            _client.ping()
        except Exception:
            logger.info("doc_lock_requests: Redis unavailable — lock requests disabled")
            _broken = True
            return None
    return _client


def _key(doc_id: str) -> str:
    return f"doclockreq:{doc_id}"


def request_edit(doc_id: str, *, user_id: str, name: str) -> None:
    """Record ``user_id`` as wanting the edit lock on ``doc_id`` (idempotent — refreshes the ts)."""
    r = _redis()
    if r is None:
        return
    try:
        r.hset(_key(doc_id), user_id, json.dumps({"name": name, "ts": time.time()}))
        r.expire(_key(doc_id), _KEY_TTL)
    except Exception:
        pass


def list_requests(doc_id: str, *, exclude_user_id: Optional[str] = None) -> list[dict]:
    """Pending edit requests (oldest first), dropping any older than ``TTL_SECONDS``."""
    r = _redis()
    if r is None:
        return []
    try:
        raw = r.hgetall(_key(doc_id))
    except Exception:
        return []
    now = time.time()
    out: list[dict] = []
    stale: list[str] = []
    for uid, blob in (raw or {}).items():
        uid = uid.decode() if isinstance(uid, bytes) else uid
        try:
            d = json.loads(blob)
        except Exception:
            continue
        if now - float(d.get("ts", 0)) > TTL_SECONDS:
            stale.append(uid)
            continue
        if exclude_user_id and uid == str(exclude_user_id):
            continue
        out.append({"user_id": uid, "name": d.get("name"), "at": d.get("ts")})
    if stale:
        try:
            r.hdel(_key(doc_id), *stale)
        except Exception:
            pass
    return sorted(out, key=lambda x: x["at"] or 0)


def clear(doc_id: str, *, user_id: Optional[str] = None) -> None:
    """Drop one requester (``user_id``) or all pending requests for the doc."""
    r = _redis()
    if r is None:
        return
    try:
        if user_id is None:
            r.delete(_key(doc_id))
        else:
            r.hdel(_key(doc_id), str(user_id))
    except Exception:
        pass
