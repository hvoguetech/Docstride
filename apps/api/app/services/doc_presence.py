"""Ephemeral per-document presence — "who's viewing / editing this PRD right now".

Redis-backed with a short TTL: each open editor heartbeats every ~15s; a user counts as present
while their last heartbeat is within ``TTL_SECONDS``. No DB (presence is transient). Fail-safe: any
Redis hiccup degrades to "just me" rather than erroring a doc view. This is also the awareness
substrate the Phase-1 real-time (live cursors) will reuse.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)

TTL_SECONDS = 30  # a heartbeat older than this is considered gone (client beats every ~15s)
_KEY_TTL = 3600   # abandoned doc keys self-expire after an hour

_client = None
_broken = False


def _redis():
    """Lazy sync Redis client, or None when unavailable (→ presence degrades to self-only)."""
    global _client, _broken
    if _broken:
        return None
    if _client is None:
        try:
            import redis
            _client = redis.Redis.from_url(settings.REDIS_URL, socket_timeout=2)
            _client.ping()
        except Exception:
            logger.info("doc_presence: Redis unavailable — presence degrades to self-only")
            _broken = True
            return None
    return _client


def _key(doc_id: str) -> str:
    return f"docpresence:{doc_id}"


def heartbeat(doc_id: str, *, user_id: str, name: str, editing: bool) -> list[dict]:
    """Record this user as present (viewing, or editing) and return everyone currently present."""
    now = time.time()
    r = _redis()
    if r is None:
        return [{"user_id": user_id, "name": name, "editing": editing, "last_seen": now}]
    try:
        r.hset(_key(doc_id), user_id,
               json.dumps({"name": name, "editing": bool(editing), "ts": now}))
        r.expire(_key(doc_id), _KEY_TTL)
    except Exception:
        return [{"user_id": user_id, "name": name, "editing": editing, "last_seen": now}]
    return list_present(doc_id)


def leave(doc_id: str, *, user_id: str) -> None:
    """Remove a user immediately (on close/blur). Best-effort."""
    r = _redis()
    if r is None:
        return
    try:
        r.hdel(_key(doc_id), user_id)
    except Exception:
        pass


def list_present(doc_id: str) -> list[dict]:
    """Everyone with a fresh heartbeat, newest first. Prunes stale entries as it reads."""
    r = _redis()
    if r is None:
        return []
    try:
        raw = r.hgetall(_key(doc_id)) or {}
    except Exception:
        return []
    now = time.time()
    out: list[dict] = []
    stale: list[bytes] = []
    for uid, blob in raw.items():
        uid_s = uid.decode() if isinstance(uid, bytes) else uid
        try:
            d = json.loads(blob)
        except Exception:
            stale.append(uid)
            continue
        if now - float(d.get("ts", 0)) > TTL_SECONDS:
            stale.append(uid)
            continue
        out.append({"user_id": uid_s, "name": d.get("name") or "",
                    "editing": bool(d.get("editing")), "last_seen": float(d.get("ts", 0))})
    if stale:
        try:
            r.hdel(_key(doc_id), *stale)
        except Exception:
            pass
    out.sort(key=lambda p: p["last_seen"], reverse=True)
    return out
