"""Gmail connector.

Gmail is pull-based even when "pushed": a Pub/Sub notification carries only
``{emailAddress, historyId}`` — not the message. You then call the Gmail API
(history.list → messages.get) to fetch content. The live Google calls are gated on
config (and easily mocked in tests); the pure functions here — Pub/Sub decode and
MIME→IssueEvent parsing — are fully unit-testable offline.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from typing import Optional

from ...schemas.support import IssueEvent

_QUOTE_MARKERS = re.compile(r"^On .*wrote:$", re.MULTILINE)  # crude reply-quote trim


def decode_pubsub_push(body: dict) -> Optional[dict]:
    """Decode a Pub/Sub push envelope → the inner Gmail notification {emailAddress, historyId}.

    (Verifying the Pub/Sub OIDC token is done at the endpoint, against GMAIL_PUBSUB_AUDIENCE.)
    """
    msg = (body or {}).get("message") or {}
    data = msg.get("data")
    if not data:
        return None
    try:
        decoded = base64.b64decode(data).decode("utf-8")
        return json.loads(decoded)
    except (binascii.Error, ValueError):
        return None


def _b64url_decode(data: str) -> str:
    if not data:
        return ""
    pad = "=" * (-len(data) % 4)
    try:
        return base64.urlsafe_b64decode(data + pad).decode("utf-8", errors="replace")
    except (binascii.Error, ValueError):
        return ""


def _header(headers: list[dict], name: str) -> Optional[str]:
    for h in headers or []:
        if (h.get("name") or "").lower() == name.lower():
            return h.get("value")
    return None


def _extract_plaintext(payload: dict) -> str:
    """Walk the MIME tree for the first text/plain part (fallback: top-level body)."""
    mime = payload.get("mimeType", "")
    body = payload.get("body", {}) or {}
    if mime == "text/plain" and body.get("data"):
        return _b64url_decode(body["data"])
    for part in payload.get("parts", []) or []:
        text = _extract_plaintext(part)
        if text:
            return text
    if body.get("data"):  # last resort (may be html)
        return _b64url_decode(body["data"])
    return ""


def _strip_quotes(text: str) -> str:
    """Trim quoted reply chains/signatures so dedup sees the new content."""
    m = _QUOTE_MARKERS.search(text)
    if m:
        text = text[: m.start()]
    return text.strip()


def parse_message(message: dict) -> IssueEvent:
    """Map a Gmail ``users.messages.get`` resource → IssueEvent."""
    payload = message.get("payload", {}) or {}
    headers = payload.get("headers", []) or []
    sender = _header(headers, "From")
    # "Name <email>" → email
    email = None
    if sender:
        em = re.search(r"<([^>]+)>", sender)
        email = em.group(1) if em else sender.strip()

    body = _strip_quotes(_extract_plaintext(payload)) or (message.get("snippet") or "")
    return IssueEvent(
        channel="gmail",
        source_message_id=message.get("id"),
        reporter_external_id=email,
        reporter_display=sender,
        subject=_header(headers, "Subject"),
        body=body,
        raw_meta={
            "thread_id": message.get("threadId"),
            "history_id": message.get("historyId"),
            "label_ids": message.get("labelIds"),
        },
    )
