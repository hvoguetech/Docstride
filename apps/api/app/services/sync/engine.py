"""The provider-agnostic sync engine (atlas #412 / P2-P3) — the wiring the foundation left
for later. It is DB-aware; it never touches a Linear/Jira SDK directly (only the
``SyncProvider`` port). Two directions, one echo guard:

- ``push_issue`` (outbound, atlas → external): build the ``CanonicalIssue`` from an atlas
  ``Issue``, create-or-update the external counterpart via the provider, and stamp the
  ``IssueSyncLink`` with the pushed content hash (``origin='atlas'``). If nothing changed
  since the last push (same hash) it's a no-op, so re-emitting an event is cheap.

- ``apply_webhook_event`` (inbound, external → atlas): a verified+parsed ``WebhookEvent``
  is dropped when its content hashes to the link's ``sync_hash`` (our own write echoing
  back); otherwise it's applied to the atlas ``Issue`` and the link re-stamped
  (``origin='external'``).

Both paths are best-effort and idempotent. ``connection`` / ``provider`` are injectable so
the whole engine is unit-testable against an in-memory fake with no network.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy.orm import Session

from ...core.crypto import decrypt_secret
from ...models.issue import Issue, IssuePriority, IssueState, ISSUE_STATUSES
from ...models.sync_integration import (
    IssueSyncLink,
    ProjectSyncMapping,
    WorkspaceLinearConnection,
)
from .canonical import CanonicalIssue, CanonicalUserRef
from .mapping import compute_sync_hash, field_maps_from, is_echo
from .provider import SyncProvider, WebhookEvent
from . import registry

logger = logging.getLogger(__name__)

_UNSET = object()


# ── connection resolution ──────────────────────────────────────────────────────────────
def connection_for(db: Session, workspace_id, provider_key: str) -> Optional[object]:
    """Build the provider-specific ``conn`` holder (decrypted token) for a workspace, or
    ``None`` if the workspace hasn't connected that provider."""
    if provider_key == "linear":
        row = (db.query(WorkspaceLinearConnection)
               .filter(WorkspaceLinearConnection.workspace_id == workspace_id).first())
        if not row:
            return None
        token = decrypt_secret(row.access_token_enc)
        if not token:
            return None
        from .linear import LinearConn
        # A personal API key ("lin_api_...") is sent verbatim; an OAuth token is Bearer.
        return LinearConn(token=token, bearer=not token.startswith("lin_api_"))
    return None


def mapping_for(db: Session, repository_id, provider_key: str) -> Optional[ProjectSyncMapping]:
    return (db.query(ProjectSyncMapping)
            .filter(ProjectSyncMapping.repository_id == repository_id,
                    ProjectSyncMapping.provider == provider_key)
            .first())


# ── canonical <-> atlas Issue ───────────────────────────────────────────────────────────
def canonical_from_issue(issue: Issue) -> CanonicalIssue:
    """Snapshot an atlas ``Issue`` into the engine's lingua franca (atlas vocabulary)."""
    prio = issue.priority.value if isinstance(issue.priority, IssuePriority) else (issue.priority or "normal")
    return CanonicalIssue(
        title=issue.title or "",
        body=issue.body or "",
        status=(issue.status or "open"),
        priority=prio,
        type=(issue.type or "task"),
        assignees=[CanonicalUserRef(email=u.email, display_name=getattr(u, "username", None))
                   for u in (issue.assignees or []) if getattr(u, "email", None)],
        labels=sorted(l.name for l in (issue.labels or []) if getattr(l, "name", None)),
    )


def _apply_canonical_to_issue(issue: Issue, canonical: CanonicalIssue,
                              mapping: Optional[ProjectSyncMapping]) -> bool:
    """Write an inbound canonical issue onto the atlas ``Issue`` (content fields only —
    labels/assignees stay atlas-owned in v1). Honours ``auto_close_policy`` for the close
    transition. Returns True if anything changed."""
    changed = False
    if canonical.title and canonical.title != issue.title:
        issue.title = canonical.title
        changed = True
    if canonical.body != (issue.body or "") and canonical.body is not None:
        issue.body = canonical.body
        changed = True

    # priority (only if it's a valid atlas priority)
    if canonical.priority in {p.value for p in IssuePriority} and canonical.priority != (
            issue.priority.value if isinstance(issue.priority, IssuePriority) else issue.priority):
        issue.priority = IssuePriority(canonical.priority)
        changed = True

    # status — a close is governed by the mapping's auto_close_policy.
    new_status = canonical.status
    if new_status in ISSUE_STATUSES and new_status != issue.status:
        policy = getattr(mapping, "auto_close_policy", "human_gated") if mapping else "human_gated"
        is_close = new_status == "closed"
        if is_close and policy == "human_gated":
            # Never auto-close from an external event — a human closes in atlas. The
            # "external says done" signal is surfaced elsewhere (link.last_direction).
            pass
        elif is_close and policy == "ignore":
            pass
        else:
            from ..issue_status import set_status
            set_status(None, issue, new_status, note="Synced from the linked tracker")
            # Keep the open/closed axis consistent with status (model invariant).
            issue.state = IssueState.CLOSED if new_status == "closed" else IssueState.OPEN
            changed = True
    return changed


# ── outbound: atlas → external ──────────────────────────────────────────────────────────
def push_issue(db: Session, issue_id, provider_key: str = "linear", *,
               _provider: Optional[SyncProvider] = None, _conn: Any = _UNSET) -> dict:
    """Create-or-update the external counterpart of an atlas issue. No-op (cheap) when the
    repo has no enabled mapping for this provider, when direction forbids push, or when
    nothing changed since the last push."""
    issue = db.query(Issue).filter(Issue.id == issue_id).first()
    if not issue:
        return {"status": "skipped", "reason": "issue_not_found"}

    mapping = mapping_for(db, issue.repository_id, provider_key)
    if not mapping or not mapping.enabled:
        return {"status": "skipped", "reason": "no_mapping"}
    if mapping.direction == "pull":
        return {"status": "skipped", "reason": "direction_pull"}

    provider = _provider or registry.get_provider(provider_key)
    if not provider:
        return {"status": "skipped", "reason": "no_provider"}
    conn = _conn if _conn is not _UNSET else connection_for(db, mapping.workspace_id, provider_key)

    canonical = canonical_from_issue(issue)
    maps = field_maps_from(mapping)
    new_hash = compute_sync_hash(canonical)

    link = (db.query(IssueSyncLink)
            .filter(IssueSyncLink.provider == provider_key,
                    IssueSyncLink.entity_type == "issue",
                    IssueSyncLink.entity_id == issue.id).first())

    if link is None:
        ref = provider.create_issue(conn, maps, mapping.external_project_id, canonical)
        link = IssueSyncLink(
            workspace_id=mapping.workspace_id, provider=provider_key, entity_type="issue",
            entity_id=issue.id, external_id=ref.external_id, external_key=ref.external_key,
            external_url=ref.external_url, sync_hash=new_hash, origin="atlas",
            last_direction="outbound", last_synced_at=_now(),
        )
        db.add(link)
        db.commit()
        return {"status": "created", "external_id": ref.external_id, "external_key": ref.external_key}

    if link.sync_hash == new_hash:
        return {"status": "unchanged", "external_id": link.external_id}

    provider.update_issue(conn, maps, link.external_id, canonical)
    link.sync_hash = new_hash
    link.origin = "atlas"
    link.last_direction = "outbound"
    link.last_synced_at = _now()
    db.commit()
    return {"status": "updated", "external_id": link.external_id}


# ── inbound: external → atlas ───────────────────────────────────────────────────────────
def apply_webhook_event(db: Session, workspace_id, provider_key: str, event: WebhookEvent, *,
                        mapping: Optional[ProjectSyncMapping] = None) -> dict:
    """Apply a verified+parsed inbound event to atlas. Issue events only in v1 (comment
    events are recognised and acknowledged but not yet written back)."""
    if event.entity_type != "issue" or event.canonical_issue is None:
        return {"status": "ignored", "reason": "unsupported_entity"}

    link = (db.query(IssueSyncLink)
            .filter(IssueSyncLink.provider == provider_key,
                    IssueSyncLink.entity_type == "issue",
                    IssueSyncLink.external_id == event.external_id).first())
    if link is None:
        # An external issue we've never linked. v1 doesn't auto-create atlas issues from
        # inbound events (which repo/author?); the link is born on the outbound push.
        return {"status": "ignored", "reason": "no_link"}

    if is_echo(event.canonical_issue, link.sync_hash):
        return {"status": "echo_suppressed", "external_id": event.external_id}

    issue = db.query(Issue).filter(Issue.id == link.entity_id).first()
    if not issue:
        return {"status": "ignored", "reason": "atlas_issue_missing"}

    resolved_mapping = mapping or mapping_for(db, issue.repository_id, provider_key)
    if resolved_mapping and resolved_mapping.direction == "push":
        return {"status": "skipped", "reason": "direction_push"}

    changed = _apply_canonical_to_issue(issue, event.canonical_issue, resolved_mapping)
    link.sync_hash = compute_sync_hash(event.canonical_issue)
    link.origin = "external"
    link.last_direction = "inbound"
    link.last_synced_at = _now()
    db.commit()
    return {"status": "applied" if changed else "no_change", "issue_number": issue.number}


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)
