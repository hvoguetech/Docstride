"""Async pub/sub broker for live run streaming (nhi.5).

This is the fan-out layer behind the run inspector's live SSE endpoint
(``GET /api/v1/runs/{run_id}/stream``). Telemetry ingest (nhi.3) and transcript
backfill (nhi.4) call :func:`publish` after writing each event; every SSE
connection subscribed to that run gets the payload pushed onto its queue and
relayed to the browser. A separate global ``fleet`` topic
(:func:`publish_fleet` / :func:`subscribe_fleet`) lets nhi.12's fleet view watch
all runs at once without subscribing to each run id.

FAN-OUT MODES (``settings.RUN_STREAM_FANOUT``)
----------------------------------------------
- **memory** (default; dev/test/single-worker): pure in-process asyncio queues.
  Subscribers only see publishes from the *same* process.
- **redis**: publishes go to a Redis pub/sub channel; every process runs a
  background listener (started in the app lifespan) that relays messages from
  Redis into its local queues. This makes SSE correct across multiple API
  replicas — a publish on worker B reaches an SSE client pinned to worker A, and
  the Celery reaper (a separate process) can push fleet frames too. The
  ``subscribe`` / ``unsubscribe`` / ``publish`` surface is identical in both
  modes; only the transport changes. If Redis is unreachable, publishes fall
  back to in-process delivery (degraded, per-process) rather than raising.

Best-effort delivery: :func:`publish` never blocks and never raises. A full
subscriber queue drops the frame for that subscriber; the canonical timeline
still lands in Postgres and clients refetch ``/events``, so a dropped live frame
is cosmetic, not data loss.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Dict, Optional, Set

from ..core.config import settings

logger = logging.getLogger(__name__)

# Per-subscriber queue depth. Each live event is a small dict; a healthy client
# drains far faster than ingest produces, so this only fills for a stalled
# connection — at which point we drop rather than block ingest.
_QUEUE_MAXSIZE = 256

# Topic name for the global fleet feed (every run's events + lifecycle).
_FLEET_TOPIC = "__fleet__"

# topic (run_id or _FLEET_TOPIC) -> set of subscriber queues.
_subscribers: Dict[str, Set["asyncio.Queue[dict]"]] = {}

# Redis pub/sub plumbing (only used when RUN_STREAM_FANOUT == "redis").
_REDIS_CHANNEL = "run_stream:events"
_redis_pub = None            # sync redis client for publishing (lazy)
_redis_pub_broken = False    # set if a publish fails → degrade to in-process
_listener_task = None        # asyncio.Task running the per-process Redis listener
_listener_redis = None       # async redis client owned by the listener


def _redis_mode() -> bool:
    return (settings.RUN_STREAM_FANOUT or "memory").lower() == "redis"


def subscribe(run_id: str) -> "asyncio.Queue[dict]":
    """Register a new subscriber for ``run_id`` and return its queue.

    The caller (the SSE generator) drains this queue and MUST call
    :func:`unsubscribe` with the same queue when the connection closes.
    """
    return _subscribe_topic(str(run_id))


def unsubscribe(run_id: str, q: "asyncio.Queue[dict]") -> None:
    """Detach a subscriber queue from ``run_id``; empties the topic when last out."""
    _unsubscribe_topic(str(run_id), q)


def publish(run_id: str, payload: dict, *, repo_id=None) -> None:
    """Fan ``payload`` out to every subscriber of ``run_id`` (and the fleet feed).

    Non-blocking and exception-safe by contract: a full subscriber queue drops
    the frame for that subscriber; nothing here ever raises into the caller, so
    ingest paths can call it unconditionally.

    ``repo_id`` tags the FLEET copy only (under ``_repo_id``) so the fleet stream can
    scope frames to a caller's accessible repos (7i5.8); the run-topic copy delivered
    to the run inspector is unchanged.
    """
    _route(str(run_id), payload)
    # Mirror onto the global fleet feed so nhi.12 sees every run's events — tagged with
    # the owning repo so the fleet stream can drop frames a caller can't access (7i5.8).
    _route(_FLEET_TOPIC, _with_repo(payload, repo_id))


def subscribe_fleet() -> "asyncio.Queue[dict]":
    """Subscribe to the global fleet feed: every run's published payloads."""
    return _subscribe_topic(_FLEET_TOPIC)


def unsubscribe_fleet(q: "asyncio.Queue[dict]") -> None:
    """Detach a fleet subscriber queue."""
    _unsubscribe_topic(_FLEET_TOPIC, q)


def publish_fleet(payload: dict, *, repo_id=None) -> None:
    """Publish a fleet-only payload (e.g. run open/close summaries for nhi.12).

    Use this for events that belong to the fleet overview but should not be
    duplicated onto a specific run's stream. Run-scoped events should use
    :func:`publish`, which already mirrors to the fleet feed.

    ``repo_id`` tags the frame (``_repo_id``) for the fleet stream's tenant scoping
    (7i5.8); an untagged frame is dropped fail-closed by the stream.
    """
    _route(_FLEET_TOPIC, _with_repo(payload, repo_id))


# ── internals ───────────────────────────────────────────────────────────────


def _with_repo(payload: dict, repo_id) -> dict:
    """Tag a fleet-bound frame with its owning repo id (as a str) for tenant scoping
    (7i5.8). Returns the payload unchanged when ``repo_id`` is None — such frames carry
    no ``_repo_id`` and are dropped fail-closed by the fleet stream's access filter."""
    if repo_id is None:
        return payload
    return {**payload, "_repo_id": str(repo_id)}


def _subscribe_topic(topic: str) -> "asyncio.Queue[dict]":
    q: "asyncio.Queue[dict]" = asyncio.Queue(maxsize=_QUEUE_MAXSIZE)
    _subscribers.setdefault(topic, set()).add(q)
    return q


def _unsubscribe_topic(topic: str, q: "asyncio.Queue[dict]") -> None:
    subs = _subscribers.get(topic)
    if not subs:
        return
    subs.discard(q)
    if not subs:
        _subscribers.pop(topic, None)


def _publish_topic(topic: str, payload: dict) -> None:
    subs = _subscribers.get(topic)
    if not subs:
        return
    # Snapshot: a subscriber may unsubscribe concurrently while we iterate.
    for q in list(subs):
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            # Slow/stalled client — drop this frame for it, keep ingest moving.
            logger.debug("run_stream: dropped frame for full queue on topic %s", topic)
        except Exception:  # pragma: no cover - defensive; publish must never raise
            logger.debug("run_stream: publish to a subscriber failed on topic %s", topic)


def _route(topic: str, payload: dict) -> None:
    """Deliver ``payload`` to ``topic``: via Redis when in redis mode (so all replicas
    receive it through their listeners), else straight to this process's queues.

    In redis mode we do NOT also fan out locally here — this process's own listener
    receives the published message and calls :func:`_publish_topic`, giving exactly-once
    local delivery. If the Redis publish fails, we fall back to local delivery so a
    Redis outage degrades to per-process streaming instead of dropping everything.
    """
    if _redis_mode() and _emit(topic, payload):
        return
    _publish_topic(topic, payload)


def _emit(topic: str, payload: dict) -> bool:
    """Publish one ``{topic, payload}`` message to the Redis channel. Returns True on
    success, False (→ caller falls back to in-process) if Redis is unavailable."""
    global _redis_pub, _redis_pub_broken
    if _redis_pub_broken:
        return False
    try:
        if _redis_pub is None:
            import redis  # redis-py (sync); only imported in redis mode
            _redis_pub = redis.Redis.from_url(
                settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2)
        _redis_pub.publish(_REDIS_CHANNEL, json.dumps({"topic": topic, "payload": payload}))
        return True
    except Exception:
        # Degrade once and stop hammering a dead Redis on every publish.
        logger.warning("run_stream: Redis publish failed; falling back to in-process fan-out")
        _redis_pub_broken = True
        return False


async def start_listener() -> None:
    """Start the per-process Redis listener (called from the app lifespan). No-op in
    memory mode or if Redis can't be reached — publishes then stay in-process."""
    global _listener_task, _listener_redis
    if not _redis_mode() or _listener_task is not None:
        return
    try:
        import redis.asyncio as aredis
        _listener_redis = aredis.Redis.from_url(settings.REDIS_URL)
        # Probe connectivity up front so a dead Redis is logged at boot, not per-message.
        await _listener_redis.ping()
    except Exception:
        logger.warning("run_stream: Redis listener unavailable; live streaming is per-process only")
        _listener_redis = None
        return
    _listener_task = asyncio.create_task(_listen(_listener_redis), name="run_stream_listener")
    logger.info("run_stream: Redis fan-out listener started on %s", _REDIS_CHANNEL)


async def _listen(client) -> None:
    """Relay every Redis message into this process's local subscriber queues."""
    pubsub = client.pubsub()
    await pubsub.subscribe(_REDIS_CHANNEL)
    try:
        async for msg in pubsub.listen():
            if msg.get("type") != "message":
                continue
            try:
                data = msg["data"]
                if isinstance(data, (bytes, bytearray)):
                    data = data.decode()
                frame = json.loads(data)
                _publish_topic(frame["topic"], frame["payload"])
            except Exception:  # pragma: no cover - never let one bad frame kill the loop
                logger.debug("run_stream: dropped a malformed Redis frame")
    except asyncio.CancelledError:
        pass
    finally:
        try:
            await pubsub.unsubscribe(_REDIS_CHANNEL)
            await pubsub.aclose()
        except Exception:
            pass


async def stop_listener() -> None:
    """Cancel the listener and close its Redis client (called from app lifespan)."""
    global _listener_task, _listener_redis
    if _listener_task is not None:
        _listener_task.cancel()
        try:
            await _listener_task
        except (asyncio.CancelledError, Exception):
            pass
        _listener_task = None
    if _listener_redis is not None:
        try:
            await _listener_redis.aclose()
        except Exception:
            pass
        _listener_redis = None
