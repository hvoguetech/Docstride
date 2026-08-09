"""Slack Web API client — OAuth code exchange + channel listing.

Thin httpx wrapper around the handful of Slack endpoints the install flow needs.
Network/HTTP details are isolated here so the routes stay declarative and tests
can monkeypatch these functions.
"""

from __future__ import annotations

import logging
from typing import Optional

import httpx

from ...core.config import settings

logger = logging.getLogger(__name__)

SLACK_AUTHORIZE_URL = "https://slack.com/oauth/v2/authorize"
SLACK_API_BASE = "https://slack.com/api"


def authorize_url(*, client_id: str, redirect_uri: str, state: str,
                  scopes: Optional[str] = None) -> str:
    """The "Add to Slack" URL the workspace owner is sent to."""
    from urllib.parse import urlencode
    q = urlencode({
        "client_id": client_id or "",
        "scope": scopes or settings.SLACK_OAUTH_SCOPES,
        "redirect_uri": redirect_uri,
        "state": state,
    })
    return f"{SLACK_AUTHORIZE_URL}?{q}"


def exchange_code(code: str, redirect_uri: str, *, client_id: str, client_secret: str
                  ) -> Optional[dict]:
    """Exchange an OAuth code for a bot token via oauth.v2.access. Returns the parsed
    response dict (``ok``=True) or None on failure."""
    try:
        resp = httpx.post(
            f"{SLACK_API_BASE}/oauth.v2.access",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": redirect_uri,
            },
            timeout=20.0,
        )
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        logger.exception("slack oauth.v2.access failed")
        return None
    if not data.get("ok"):
        logger.warning("slack oauth.v2.access not ok: %s", data.get("error"))
        return None
    return data


def post_message(bot_token: str, channel: str, text: str) -> bool:
    """Post a message to a channel via chat.postMessage (used for acks)."""
    try:
        resp = httpx.post(
            f"{SLACK_API_BASE}/chat.postMessage",
            headers={"Authorization": f"Bearer {bot_token}",
                     "Content-Type": "application/json; charset=utf-8"},
            json={"channel": channel, "text": text},
            timeout=20.0,
        )
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        logger.exception("slack chat.postMessage failed")
        return False
    if not data.get("ok"):
        logger.warning("slack chat.postMessage not ok: %s", data.get("error"))
        return False
    return True


def lookup_user_by_email(bot_token: str, email: str) -> Optional[str]:
    """Resolve a Slack user id from their email via users.lookupByEmail — so we can DM the person
    who was @mentioned. Returns the Slack user id (usable as a chat.postMessage channel) or None
    (not on this Slack / no scope / error). Best-effort; never raises."""
    if not bot_token or not email:
        return None
    try:
        resp = httpx.get(
            f"{SLACK_API_BASE}/users.lookupByEmail",
            headers={"Authorization": f"Bearer {bot_token}"},
            params={"email": email},
            timeout=15.0,
        )
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        logger.exception("slack users.lookupByEmail failed")
        return None
    if not data.get("ok"):
        logger.debug("slack users.lookupByEmail not ok: %s", data.get("error"))
        return None
    return (data.get("user") or {}).get("id")


def list_channels(bot_token: str, *, types: str = "public_channel,private_channel",
                  limit: int = 1000) -> list[dict]:
    """List conversations the bot can see (paginated). Returns
    [{id, name, is_private, is_member}] — the picker for client↔channel mapping."""
    out: list[dict] = []
    cursor = ""
    try:
        while True:
            params = {"types": types, "limit": 200, "exclude_archived": "true"}
            if cursor:
                params["cursor"] = cursor
            resp = httpx.get(
                f"{SLACK_API_BASE}/conversations.list",
                headers={"Authorization": f"Bearer {bot_token}"},
                params=params, timeout=20.0,
            )
            data = resp.json()
            if not data.get("ok"):
                logger.warning("slack conversations.list not ok: %s", data.get("error"))
                break
            for c in data.get("channels", []):
                out.append({
                    "id": c.get("id"), "name": c.get("name"),
                    "is_private": bool(c.get("is_private")),
                    "is_member": bool(c.get("is_member")),
                })
                if len(out) >= limit:
                    return out
            cursor = (data.get("response_metadata") or {}).get("next_cursor") or ""
            if not cursor:
                break
    except (httpx.HTTPError, ValueError):
        logger.exception("slack conversations.list failed")
    return out
