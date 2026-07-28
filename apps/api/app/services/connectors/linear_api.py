"""Linear API client — OAuth exchange, GraphQL reads/writes, webhook verify.

Thin httpx wrapper around the Linear GraphQL API + OAuth endpoints, isolating all
network/HTTP details so routes stay declarative and tests can monkeypatch. Mirrors the
convention in ``connectors/github_api.py`` (module-level functions, synchronous httpx,
try/except → None/[] on failure).

Auth model: OAuth 2.0 authorization-code. The workspace owner authorizes the platform
Linear app; we exchange the code for a long-lived access token and call GraphQL as
``Authorization: Bearer <token>``. Linear signs webhooks with HMAC-SHA256 of the raw body
under the app's webhook signing secret, sent in the ``Linear-Signature`` header (raw hex,
no ``sha256=`` prefix — unlike GitHub).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from typing import Optional
from urllib.parse import urlencode

import httpx

from ...core.config import settings

logger = logging.getLogger(__name__)

_API_BASE = settings.LINEAR_API_BASE.rstrip("/")
_GRAPHQL_URL = f"{_API_BASE}/graphql"
_OAUTH_TOKEN_URL = f"{_API_BASE}/oauth/token"
LINEAR_OAUTH_AUTHORIZE_URL = "https://linear.app/oauth/authorize"


# ── OAuth ─────────────────────────────────────────────────────────────────────────
def oauth_authorize_url(*, client_id: str, redirect_uri: str, state: str, scopes: str) -> str:
    """The "Connect Linear" URL the workspace owner is sent to."""
    q = urlencode({
        "client_id": client_id or "",
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": (scopes or "").replace(" ", ","),
        "state": state,
    })
    return f"{LINEAR_OAUTH_AUTHORIZE_URL}?{q}"


def exchange_oauth_code(code: str, *, client_id: str, client_secret: str,
                        redirect_uri: str) -> Optional[dict]:
    """Exchange an OAuth code for an access token. Returns parsed JSON
    ({access_token, token_type, expires_in, scope, ...}) or None on failure."""
    try:
        resp = httpx.post(
            _OAUTH_TOKEN_URL,
            data={"code": code, "redirect_uri": redirect_uri, "client_id": client_id,
                  "client_secret": client_secret, "grant_type": "authorization_code"},
            headers={"Accept": "application/json"}, timeout=20.0,
        )
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        logger.exception("linear oauth token exchange failed")
        return None
    if not data.get("access_token"):
        logger.warning("linear oauth token exchange: no access_token (%s)", data.get("error"))
        return None
    return data


# ── GraphQL ───────────────────────────────────────────────────────────────────────
def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _gql(token: str, query: str, variables: Optional[dict] = None) -> Optional[dict]:
    """Run a GraphQL query/mutation; return the ``data`` object, or None on any failure
    (HTTP error, non-200, or GraphQL ``errors``)."""
    try:
        resp = httpx.post(_GRAPHQL_URL, headers=_headers(token),
                          json={"query": query, "variables": variables or {}}, timeout=30.0)
        if resp.status_code != 200:
            logger.warning("linear graphql → %s: %s", resp.status_code, resp.text[:200])
            return None
        payload = resp.json()
    except (httpx.HTTPError, ValueError):
        logger.exception("linear graphql request failed")
        return None
    if payload.get("errors"):
        logger.warning("linear graphql errors: %s", str(payload["errors"])[:300])
        return None
    return payload.get("data")


def get_viewer(token: str) -> Optional[dict]:
    """Identify the connection: the authorizing user + their organization.
    Returns {"viewer": {...}, "organization": {...}} or None."""
    return _gql(token, """
        query { viewer { id name email } organization { id name urlKey } }
    """)


def list_teams(token: str) -> list[dict]:
    """The teams the connection can see (the Repository↔team picker). [{id,name,key}]."""
    data = _gql(token, "query { teams(first: 250) { nodes { id name key } } }")
    return (((data or {}).get("teams") or {}).get("nodes")) or []


def list_workflow_states(token: str, team_id: str) -> list[dict]:
    """The workflow states of one team (for building status_map). [{id,name,type,position}]."""
    data = _gql(token, """
        query($id: String!) {
          team(id: $id) { states(first: 250) { nodes { id name type position } } }
        }
    """, {"id": team_id})
    return ((((data or {}).get("team") or {}).get("states") or {}).get("nodes")) or []


def list_users(token: str) -> list[dict]:
    """Org members (for mapping atlas users↔Linear users by email). [{id,name,email,active}]."""
    data = _gql(token, "query { users(first: 250) { nodes { id name email active } } }")
    return (((data or {}).get("users") or {}).get("nodes")) or []


def get_issue(token: str, issue_id: str) -> Optional[dict]:
    """Fetch one issue for inbound apply / reconcile. Returns the raw issue dict or None."""
    data = _gql(token, """
        query($id: String!) {
          issue(id: $id) {
            id identifier url title description priority
            state { id name type } assignee { email } labels { nodes { name } }
          }
        }
    """, {"id": issue_id})
    return (data or {}).get("issue")


def list_labels(token: str, team_id: str) -> list[dict]:
    """A team's issue labels (for mapping atlas labels↔Linear label ids). [{id,name}]."""
    data = _gql(token, """
        query($id: String!) {
          team(id: $id) { labels(first: 250) { nodes { id name } } }
        }
    """, {"id": team_id})
    return ((((data or {}).get("team") or {}).get("labels") or {}).get("nodes")) or []


# ── writes (mutations) ────────────────────────────────────────────────────────────────
def _mutate(token: str, query: str, variables: dict, root: str) -> Optional[dict]:
    """Run a mutation and return the payload under ``root`` iff ``success`` is truthy."""
    data = _gql(token, query, variables)
    node = (data or {}).get(root)
    if not node or not node.get("success"):
        return None
    return node


def _issue_input(*, title=None, description=None, state_id=None, priority=None,
                 assignee_id=None, label_ids=None) -> dict:
    """Build a Linear Issue{Create,Update}Input, omitting unset fields."""
    inp: dict = {}
    if title is not None:
        inp["title"] = title
    if description is not None:
        inp["description"] = description
    if state_id is not None:
        inp["stateId"] = state_id
    if priority is not None:
        inp["priority"] = int(priority)          # Linear priority is an Int (0-4)
    if assignee_id is not None:
        inp["assigneeId"] = assignee_id
    if label_ids is not None:
        inp["labelIds"] = label_ids
    return inp


_ISSUE_FIELDS = "issue { id identifier url }"


def create_issue(token: str, *, team_id: str, **fields) -> Optional[dict]:
    """Create a Linear issue in ``team_id``. Returns {id, identifier, url} or None."""
    inp = _issue_input(**fields)
    inp["teamId"] = team_id
    node = _mutate(token, f"""
        mutation($input: IssueCreateInput!) {{
          issueCreate(input: $input) {{ success {_ISSUE_FIELDS} }}
        }}
    """, {"input": inp}, "issueCreate")
    return (node or {}).get("issue")


def update_issue(token: str, issue_id: str, **fields) -> Optional[dict]:
    """Update an existing Linear issue. Returns {id, identifier, url} or None."""
    node = _mutate(token, f"""
        mutation($id: String!, $input: IssueUpdateInput!) {{
          issueUpdate(id: $id, input: $input) {{ success {_ISSUE_FIELDS} }}
        }}
    """, {"id": issue_id, "input": _issue_input(**fields)}, "issueUpdate")
    return (node or {}).get("issue")


def create_comment(token: str, *, issue_id: str, body: str) -> Optional[dict]:
    """Post a comment on a Linear issue. Returns {id, url} or None."""
    node = _mutate(token, """
        mutation($input: CommentCreateInput!) {
          commentCreate(input: $input) { success comment { id url } }
        }
    """, {"input": {"issueId": issue_id, "body": body}}, "commentCreate")
    return (node or {}).get("comment")


def update_comment(token: str, comment_id: str, *, body: str) -> Optional[dict]:
    """Update an existing Linear comment. Returns {id, url} or None."""
    node = _mutate(token, """
        mutation($id: String!, $input: CommentUpdateInput!) {
          commentUpdate(id: $id, input: $input) { success comment { id url } }
        }
    """, {"id": comment_id, "input": {"body": body}}, "commentUpdate")
    return (node or {}).get("comment")


# ── webhook verification ────────────────────────────────────────────────────────────
def verify_webhook_signature(secret: str, body: bytes, signature_header: Optional[str]) -> bool:
    """Verify Linear's ``Linear-Signature`` (HMAC-SHA256 hex of the raw body) in constant
    time. Linear sends the bare hex digest (no ``sha256=`` prefix)."""
    if not secret or not signature_header:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())
