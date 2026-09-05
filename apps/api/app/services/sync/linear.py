"""``LinearProvider`` — the concrete Linear connector (atlas #412 / P1-P2).

Implements the ``SyncProvider`` port against Linear's GraphQL API + webhook format. The
engine never imports this directly; it goes through ``registry.get_provider("linear")``.

Auth: ``LinearConn`` carries the (already decrypted) token. A Linear **personal API key**
is sent verbatim in ``Authorization``; an **OAuth** access token is sent as ``Bearer <t>``
(``conn.bearer=True``). Network I/O is synchronous ``httpx`` (the engine runs inside a
Celery task / request thread, not the event loop).

Field conventions (must match ``ProjectSyncMapping`` maps + ``test_sync_foundation``):
- status  → Linear **workflow state id** (``status_map`` values are state ids).
- priority→ Linear **priority int 0..4** carried as its string form (``priority_map`` values
  are ``"0".."4"``); we ``int()`` it outbound and ``str()`` it inbound.
- labels / assignees are not written outbound in v1 (they need id resolution); they ARE
  read inbound (best-effort) so an external label/assignee change is visible in the hash.
"""

from __future__ import annotations

import hmac
import logging
from dataclasses import dataclass
from hashlib import sha256
from typing import Optional

import httpx

from .canonical import CanonicalComment, CanonicalIssue, CanonicalUserRef
from .mapping import (
    FieldMaps,
    map_labels_in,
    map_priority_in,
    map_priority_out,
    map_status_in,
    map_status_out,
)
from .provider import (
    ExternalProject,
    ExternalRef,
    ExternalState,
    SyncProvider,
    WebhookEvent,
    WebhookRouting,
)

logger = logging.getLogger(__name__)

LINEAR_API_URL = "https://api.linear.app/graphql"
_TIMEOUT = 20.0


@dataclass
class LinearConn:
    """A decrypted Linear credential. ``bearer`` distinguishes an OAuth access token (True)
    from a personal API key (False, the default)."""
    token: str
    bearer: bool = False

    @property
    def auth_header(self) -> str:
        return f"Bearer {self.token}" if self.bearer else self.token


class LinearProvider(SyncProvider):
    provider_key = "linear"

    # ── low-level GraphQL ────────────────────────────────────────────────────────────
    def _gql(self, conn: LinearConn, query: str, variables: dict) -> dict:
        resp = httpx.post(
            LINEAR_API_URL,
            json={"query": query, "variables": variables},
            headers={"Authorization": conn.auth_header, "Content-Type": "application/json"},
            timeout=_TIMEOUT,
        )
        resp.raise_for_status()
        body = resp.json()
        if body.get("errors"):
            raise RuntimeError(f"Linear GraphQL error: {body['errors']}")
        return body.get("data") or {}

    # ── connection probe ─────────────────────────────────────────────────────────────
    def validate_connection(self, conn: object) -> tuple[Optional[str], Optional[str]]:
        data = self._gql(conn, "query { organization { id name } }", {})
        org = data.get("organization") or {}
        return (org.get("id"), org.get("name"))

    # ── discovery ────────────────────────────────────────────────────────────────────
    def list_projects(self, conn: object) -> list[ExternalProject]:
        data = self._gql(conn, "query { teams(first: 250) { nodes { id name key } } }", {})
        return [
            ExternalProject(id=n["id"], name=n["name"], key=n.get("key"))
            for n in (data.get("teams") or {}).get("nodes", [])
        ]

    def list_states(self, conn: object, external_project_id: str) -> list[ExternalState]:
        q = ("query($t: ID!){ workflowStates(filter:{ team:{ id:{ eq:$t } } }, first: 100)"
             " { nodes { id name type } } }")
        data = self._gql(conn, q, {"t": external_project_id})
        return [
            ExternalState(id=n["id"], name=n["name"], type=n.get("type"))
            for n in (data.get("workflowStates") or {}).get("nodes", [])
        ]

    # ── native → canonical ───────────────────────────────────────────────────────────
    def _issue_to_canonical(self, maps: FieldMaps, node: dict) -> CanonicalIssue:
        state = node.get("state") or {}
        assignee = node.get("assignee") or {}
        labels = [n["name"] for n in (node.get("labels") or {}).get("nodes", []) if n.get("name")]
        prio = node.get("priority")
        assignees = []
        if assignee.get("email"):
            assignees.append(CanonicalUserRef(
                email=assignee.get("email"), external_id=assignee.get("id"),
                display_name=assignee.get("name")))
        return CanonicalIssue(
            title=node.get("title") or "",
            body=node.get("description") or "",
            status=map_status_in(state.get("id"), maps) or "open",
            priority=(map_priority_in(str(prio), maps) or "normal") if prio is not None else "normal",
            assignees=assignees,
            labels=map_labels_in(labels, maps),
            external_id=node.get("id"),
            external_key=node.get("identifier"),
            external_url=node.get("url"),
        )

    _ISSUE_FIELDS = ("id identifier url title description priority "
                     "state { id name type } assignee { id email name } "
                     "labels { nodes { name } }")

    def fetch_issue(self, conn: object, maps: FieldMaps, external_id: str) -> CanonicalIssue:
        q = f"query($id: String!){{ issue(id: $id){{ {self._ISSUE_FIELDS} }} }}"
        data = self._gql(conn, q, {"id": external_id})
        return self._issue_to_canonical(maps, data.get("issue") or {})

    # ── canonical → native (outbound writes) ─────────────────────────────────────────
    def _issue_input(self, maps: FieldMaps, issue: CanonicalIssue, *, team_id: Optional[str]) -> dict:
        inp: dict = {"title": issue.title, "description": issue.body}
        if team_id:
            inp["teamId"] = team_id
        state_id = map_status_out(issue.status, maps)
        if state_id:
            inp["stateId"] = state_id
        prio = map_priority_out(issue.priority, maps)
        if prio is not None:
            try:
                inp["priority"] = int(prio)
            except (TypeError, ValueError):
                pass
        return inp

    def create_issue(self, conn: object, maps: FieldMaps,
                     external_project_id: str, issue: CanonicalIssue) -> ExternalRef:
        q = ("mutation($input: IssueCreateInput!){ issueCreate(input: $input)"
             " { success issue { id identifier url } } }")
        data = self._gql(conn, q, {"input": self._issue_input(maps, issue, team_id=external_project_id)})
        node = ((data.get("issueCreate") or {}).get("issue")) or {}
        return ExternalRef(external_id=node.get("id"), external_key=node.get("identifier"),
                           external_url=node.get("url"))

    def update_issue(self, conn: object, maps: FieldMaps,
                     external_id: str, issue: CanonicalIssue) -> ExternalRef:
        q = ("mutation($id: String!, $input: IssueUpdateInput!){"
             " issueUpdate(id: $id, input: $input){ success } }")
        self._gql(conn, q, {"id": external_id, "input": self._issue_input(maps, issue, team_id=None)})
        return ExternalRef(external_id=external_id)

    def create_comment(self, conn: object, external_issue_id: str,
                       comment: CanonicalComment) -> ExternalRef:
        q = ("mutation($input: CommentCreateInput!){ commentCreate(input: $input)"
             " { success comment { id url } } }")
        data = self._gql(conn, q, {"input": {"issueId": external_issue_id, "body": comment.body}})
        node = ((data.get("commentCreate") or {}).get("comment")) or {}
        return ExternalRef(external_id=node.get("id"), external_url=node.get("url"))

    def update_comment(self, conn: object, external_comment_id: str,
                       comment: CanonicalComment) -> ExternalRef:
        q = ("mutation($id: String!, $input: CommentUpdateInput!){"
             " commentUpdate(id: $id, input: $input){ success } }")
        self._gql(conn, q, {"id": external_comment_id, "input": {"body": comment.body}})
        return ExternalRef(external_id=external_comment_id)

    # ── webhook (inbound) ────────────────────────────────────────────────────────────
    def verify_webhook(self, headers: dict, raw_body: bytes, secret: str) -> bool:
        """Linear signs the raw body with HMAC-SHA256 (hex) in ``Linear-Signature``."""
        if not secret:
            return False
        sig = headers.get("linear-signature") or headers.get("Linear-Signature") or ""
        expected = hmac.new(secret.encode("utf-8"), raw_body, sha256).hexdigest()
        return bool(sig) and hmac.compare_digest(sig, expected)

    _ACTION_MAP = {"create": "created", "update": "updated", "remove": "removed"}

    def route_webhook(self, payload: dict) -> Optional[WebhookRouting]:
        etype = (payload.get("type") or "").lower()      # "Issue" | "Comment"
        if etype not in ("issue", "comment"):
            return None
        data = payload.get("data") or {}
        team = data.get("team") or {}
        return WebhookRouting(
            org_id=payload.get("organizationId"),
            external_project_id=team.get("id") or data.get("teamId"),
            external_id=data.get("id"),
            entity_type=etype,
            action=self._ACTION_MAP.get(payload.get("action"), "updated"),
        )

    def parse_webhook(self, maps: FieldMaps, payload: dict) -> Optional[WebhookEvent]:
        etype = (payload.get("type") or "").lower()
        action = self._ACTION_MAP.get(payload.get("action"), "updated")
        data = payload.get("data") or {}
        ext_id = data.get("id")
        if not ext_id:
            return None
        if etype == "issue":
            return WebhookEvent(
                action=action, entity_type="issue", external_id=ext_id,
                canonical_issue=self._issue_to_canonical(maps, data), raw=payload,
            )
        if etype == "comment":
            user = data.get("user") or {}
            return WebhookEvent(
                action=action, entity_type="comment", external_id=ext_id,
                external_issue_id=(data.get("issue") or {}).get("id") or data.get("issueId"),
                canonical_comment=CanonicalComment(
                    body=data.get("body") or "",
                    author=CanonicalUserRef(email=user.get("email"), display_name=user.get("name")),
                    external_id=ext_id, external_url=data.get("url"),
                ),
                raw=payload,
            )
        return None
