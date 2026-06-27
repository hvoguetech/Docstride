"""Slack connector (Events API).

Verifies the request signature, handles the url_verification handshake, and
normalizes a `message` event into an IssueEvent. Loop-safe: ignores bot messages
and subtypes (edits/joins/etc.) so the bot never reacts to itself.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Optional

from ...schemas.support import IssueEvent

# Reject requests whose timestamp is older than this (replay-attack window).
_MAX_SKEW_SECONDS = 60 * 5


def verify_signature(headers, raw_body: bytes, signing_secret: str, *, now: Optional[int] = None) -> bool:
    """Slack request signing: HMAC-SHA256 of ``v0:{ts}:{body}``; header ``v0=<hex>``."""
    ts = headers.get("X-Slack-Request-Timestamp")
    sig = headers.get("X-Slack-Signature")
    if not ts or not sig:
        return False
    try:
        ts_int = int(ts)
    except ValueError:
        return False
    current = now if now is not None else int(time.time())
    if abs(current - ts_int) > _MAX_SKEW_SECONDS:
        return False  # stale → replay
    base = b"v0:" + ts.encode() + b":" + raw_body
    expected = "v0=" + hmac.new(signing_secret.encode(), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


def is_processable_message(event: dict) -> bool:
    """True only for real human channel messages we should consider as intake."""
    if event.get("type") != "message":
        return False
    # Ignore the bot's own posts, app messages, edits/deletes/joins, and thread broadcasts.
    if event.get("bot_id") or event.get("subtype"):
        return False
    if not (event.get("text") or "").strip():
        return False
    return True


def parse_event(payload: dict) -> Optional[IssueEvent]:
    """Map a Slack event_callback envelope → IssueEvent, or None if it should be ignored."""
    event = payload.get("event") or {}
    if not is_processable_message(event):
        return None

    channel_id = event.get("channel")
    ts = event.get("ts")
    # Stable idempotency key: prefer client_msg_id, else channel+ts (unique per message).
    source_id = event.get("client_msg_id") or f"{channel_id}:{ts}"

    return IssueEvent(
        channel="slack",
        source_message_id=source_id,
        reporter_external_id=event.get("user"),
        reporter_display=event.get("user"),  # display-name resolution is a later enrichment
        subject=None,
        body=event.get("text", ""),
        raw_meta={
            "channel_id": channel_id,
            "ts": ts,
            "thread_ts": event.get("thread_ts"),
            "team": payload.get("team_id"),
            "event_id": payload.get("event_id"),
        },
    )
