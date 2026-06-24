"""In-process async pub/sub broker for live run streaming (nhi.5).

This is the fan-out layer behind the run inspector's live SSE endpoint
(``GET /api/v1/runs/{run_id}/stream``). Telemetry ingest (nhi.3) and transcript
backfill (nhi.4) call :func:`publish` after writing each event; every SSE
connection subscribed to that run gets the payload pushed onto its queue and
relayed to the browser. A separate global ``fleet`` topic
(:func:`publish_fleet` / :func:`subscribe_fleet`) lets nhi.12's fleet view watch
all runs at once without subscribing to each run id.

Design constraints (kept deliberately minimal):

- **Dependency-free**: pure :mod:`asyncio`. No Redis, no extra packages.
- **Best-effort delivery**: :func:`publish` never blocks and never raises. If a
  subscriber's queue is full (a slow/stuck client), the payload is dropped for
  that subscriber rather than back-pressuring ingest. The canonical timeline
  still lands in Postgres, and clients refetch ``/events`` on the ``reconciled``
  signal, so a dropped live frame is cosmetic, not data loss.

SINGLE-PROCESS LIMITATION
-------------------------
This broker lives in one Python process's memory. It only fans out to
subscribers *attached to the same worker that received the publish*. With a
single Uvicorn worker (the current deployment) that is every subscriber. Under
multiple workers / replicas (gunicorn ``-w N``, a multi-instance cloud deploy),
an SSE client pinned to worker A will NOT see events ingested on worker B.
Going multi-worker requires swapping this in-memory fan-out for a shared
broker (Redis pub/sub, Postgres ``LISTEN/NOTIFY``, or NATS) while keeping the
same ``subscribe`` / ``unsubscribe`` / ``publish`` surface.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Dict, Set

logger = logging.getLogger(__name__)

# Per-subscriber queue depth. Each live event is a small dict; a healthy client
# drains far faster than ingest produces, so this only fills for a stalled
# connection — at which point we drop rather than block ingest.
_QUEUE_MAXSIZE = 256

# Topic name for the global fleet feed (every run's events + lifecycle).
_FLEET_TOPIC = "__fleet__"

# topic (run_id or _FLEET_TOPIC) -> set of subscriber queues.
_subscribers: Dict[str, Set["asyncio.Queue[dict]"]] = {}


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
    _publish_topic(str(run_id), payload)
    # Mirror onto the global fleet feed so nhi.12 sees every run's events — tagged with
    # the owning repo so the fleet stream can drop frames a caller can't access (7i5.8).
    _publish_topic(_FLEET_TOPIC, _with_repo(payload, repo_id))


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
    _publish_topic(_FLEET_TOPIC, _with_repo(payload, repo_id))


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
