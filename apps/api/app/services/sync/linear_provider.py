"""``LinearProvider`` — the Linear implementation of the ``SyncProvider`` port.

Outbound (atlas → Linear) is implemented here for P2 (#415): it translates a
``CanonicalIssue``/``CanonicalComment`` into Linear GraphQL mutations, resolving atlas
values to Linear ids via the per-repo ``FieldMaps`` + Linear lookups (status→stateId,
priority→Int, labels→labelIds, first assignee email→assigneeId). The connection object
``conn`` is the workspace's decrypted Linear access token (a str).

Inbound (``fetch_issue`` / ``parse_webhook``) is P3 (#416); those methods raise until then
so nothing silently no-ops.
"""

from __future__ import annotations

from typing import Optional

from ..connectors import linear_api
from .canonical import CanonicalComment, CanonicalIssue, CanonicalUserRef
from .mapping import (
    FieldMaps, map_labels_in, map_labels_out, map_priority_in, map_priority_out,
    map_status_in, map_status_out,
)
from .provider import (
    ExternalProject, ExternalRef, ExternalState, SyncProvider, SyncTransientError,
    WebhookEvent,
)

# Linear webhook action → normalized WebhookEvent action.
_ACTIONS = {"create": "created", "update": "updated", "remove": "removed"}


class LinearProvider(SyncProvider):
    provider_key = "linear"

    # ── discovery ──────────────────────────────────────────────────────────────
    def list_projects(self, conn: object) -> list[ExternalProject]:
        return [ExternalProject(id=t["id"], name=t.get("name") or "", key=t.get("key"))
                for t in linear_api.list_teams(conn)]

    def list_states(self, conn: object, external_project_id: str) -> list[ExternalState]:
        return [ExternalState(id=s["id"], name=s.get("name") or "", type=s.get("type"))
                for s in linear_api.list_workflow_states(conn, external_project_id)]

    # ── outbound field resolution ───────────────────────────────────────────────
    def _priority(self, issue: CanonicalIssue, maps: FieldMaps) -> Optional[int]:
        v = map_priority_out(issue.priority, maps)
        try:
            return int(v) if v is not None else None
        except (ValueError, TypeError):
            return None

    def _assignee_id(self, conn: object, issue: CanonicalIssue) -> Optional[str]:
        """First atlas assignee's email → Linear user id (org-wide lookup). Best-effort."""
        emails = [a.email for a in issue.assignees if a and a.email]
        if not emails:
            return None
        target = emails[0].strip().lower()
        for u in linear_api.list_users(conn):
            if (u.get("email") or "").strip().lower() == target:
                return u.get("id")
        return None

    def _label_ids(self, conn: object, team_id: str, issue: CanonicalIssue,
                   maps: FieldMaps) -> Optional[list[str]]:
        """Map atlas label names → Linear label ids for this team (existing labels only —
        create-if-missing is a later enhancement). Best-effort; unknown names are dropped."""
        names = map_labels_out(issue.labels, maps)
        if not names:
            return None
        want = {n.strip().lower() for n in names}
        ids = [l["id"] for l in linear_api.list_labels(conn, team_id)
               if (l.get("name") or "").strip().lower() in want]
        return ids or None

    # ── outbound writes ─────────────────────────────────────────────────────────
    def create_issue(self, conn: object, maps: FieldMaps, external_project_id: str,
                     issue: CanonicalIssue) -> ExternalRef:
        res = linear_api.create_issue(
            conn, team_id=external_project_id, title=issue.title, description=issue.body,
            state_id=map_status_out(issue.status, maps), priority=self._priority(issue, maps),
            assignee_id=self._assignee_id(conn, issue),
            label_ids=self._label_ids(conn, external_project_id, issue, maps))
        if not res:
            raise SyncTransientError("linear issueCreate failed")
        return ExternalRef(external_id=res["id"], external_key=res.get("identifier"),
                           external_url=res.get("url"))

    def update_issue(self, conn: object, maps: FieldMaps, external_project_id: str,
                     external_id: str, issue: CanonicalIssue) -> ExternalRef:
        res = linear_api.update_issue(
            conn, external_id, title=issue.title, description=issue.body,
            state_id=map_status_out(issue.status, maps), priority=self._priority(issue, maps),
            assignee_id=self._assignee_id(conn, issue),
            label_ids=self._label_ids(conn, external_project_id, issue, maps))
        if not res:
            raise SyncTransientError("linear issueUpdate failed")
        return ExternalRef(external_id=res["id"], external_key=res.get("identifier"),
                           external_url=res.get("url"))

    def create_comment(self, conn: object, external_issue_id: str,
                       comment: CanonicalComment) -> ExternalRef:
        res = linear_api.create_comment(conn, issue_id=external_issue_id, body=comment.body)
        if not res:
            raise SyncTransientError("linear commentCreate failed")
        return ExternalRef(external_id=res["id"], external_url=res.get("url"))

    def update_comment(self, conn: object, external_comment_id: str,
                       comment: CanonicalComment) -> ExternalRef:
        res = linear_api.update_comment(conn, external_comment_id, body=comment.body)
        if not res:
            raise SyncTransientError("linear commentUpdate failed")
        return ExternalRef(external_id=res["id"], external_url=res.get("url"))

    # ── inbound (P3 #416) ───────────────────────────────────────────────────────
    def verify_webhook(self, headers: dict, raw_body: bytes, secret: str) -> bool:
        sig = headers.get("linear-signature") or headers.get("Linear-Signature")
        return linear_api.verify_webhook_signature(secret, raw_body, sig)

    def _issue_from_data(self, data: dict, maps: FieldMaps) -> CanonicalIssue:
        """Map a Linear issue payload (webhook ``data`` or a fetched issue) → canonical.
        Status/priority left EMPTY when unmapped, so the engine skips them (never clobbers
        an atlas value with a default)."""
        state = data.get("state") or {}
        ext_state = state.get("id") or data.get("stateId")
        status = map_status_in(ext_state, maps) if ext_state else None
        prio = data.get("priority")
        priority = map_priority_in(str(prio), maps) if prio not in (None, "") else None
        labels_raw = data.get("labels") or []
        names = [l.get("name") for l in labels_raw if isinstance(l, dict) and l.get("name")]
        assignee = data.get("assignee") or {}
        return CanonicalIssue(
            title=data.get("title") or "",
            body=data.get("description") or "",
            status=status or "",
            priority=priority or "",
            assignees=[CanonicalUserRef(email=assignee["email"])] if assignee.get("email") else [],
            labels=map_labels_in(names, maps),
            external_id=data.get("id"), external_key=data.get("identifier"),
            external_url=data.get("url"),
        )

    def fetch_issue(self, conn: object, maps: FieldMaps, external_id: str) -> CanonicalIssue:
        data = linear_api.get_issue(conn, external_id)
        if not data:
            raise SyncTransientError("linear get_issue failed")
        data = dict(data)
        labels = data.get("labels")
        if isinstance(labels, dict):                 # query returns {nodes:[...]}, webhook a list
            data["labels"] = labels.get("nodes") or []
        return self._issue_from_data(data, maps)

    def parse_webhook(self, maps: FieldMaps, payload: dict) -> Optional[WebhookEvent]:
        action = _ACTIONS.get(payload.get("action"))
        data = payload.get("data") or {}
        external_id = data.get("id")
        if action is None or not external_id:
            return None
        etype = payload.get("type")
        if etype == "Issue":
            return WebhookEvent(action=action, entity_type="issue", external_id=external_id,
                                canonical_issue=self._issue_from_data(data, maps), raw=payload)
        if etype == "Comment":
            author = data.get("user") or {}
            comment = CanonicalComment(
                body=data.get("body") or "",
                author=CanonicalUserRef(email=author["email"]) if author.get("email") else None,
                external_id=external_id, external_url=data.get("url"))
            return WebhookEvent(action=action, entity_type="comment", external_id=external_id,
                                external_issue_id=data.get("issueId") or (data.get("issue") or {}).get("id"),
                                canonical_comment=comment, raw=payload)
        return None
