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


def is_configured() -> bool:
    """True when the platform Slack app credentials are present."""
    return bool(settings.SLACK_CLIENT_ID and settings.SLACK_CLIENT_SECRET)


def authorize_url(*, redirect_uri: str, state: str) -> str:
    """The "Add to Slack" URL the workspace owner is sent to."""
    from urllib.parse import urlencode
    q = urlencode({
        "client_id": settings.SLACK_CLIENT_ID or "",
        "scope": settings.SLACK_OAUTH_SCOPES,
        "redirect_uri": redirect_uri,
        "state": state,
    })
    return f"{SLACK_AUTHORIZE_URL}?{q}"


def exchange_code(code: str, redirect_uri: str) -> Optional[dict]:
    """Exchange an OAuth code for a bot token via oauth.v2.access. Returns the parsed
    response dict (``ok``=True) or None on failure."""
    try:
        resp = httpx.post(
            f"{SLACK_API_BASE}/oauth.v2.access",
            data={
                "client_id": settings.SLACK_CLIENT_ID,
                "client_secret": settings.SLACK_CLIENT_SECRET,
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
