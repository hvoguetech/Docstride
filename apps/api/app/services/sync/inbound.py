"""Inbound sync — apply an external (Linear) webhook change to atlas. P3 #416.

This is the half that makes sync two-way. It's provider-agnostic: the caller passes the raw
verified payload + provider key; we resolve the atlas entity via ``IssueSyncLink``, then parse
with that repo's field maps.

Loop-safety (the crux of 2-way):
- **Echo suppression** — drop an inbound event whose narrow ``echo_hash`` (title/body/status)
  matches the stored one; that's our own outbound write bouncing back. The full ``sync_hash``
  can't be used because Linear can't reproduce an atlas issue's type/multi-assignee/labels.
- **Loop break** — after applying, restamp ``sync_hash`` from the ATLAS side (what the next
  outbound push will compute) so the commit-listener-triggered push is a no-op; and restamp
  ``echo_hash`` from the EXTERNAL side (last-seen core state) so a human-gated close doesn't
  re-fire on every later webhook.

v1 scope: apply title, description, status (+ human-gated close via ``auto_close_policy``) and
comments. Assignee / label / priority INBOUND are deferred (outbound stays full-fidelity) —
Linear's single-assignee + label-drop asymmetries make them unsafe to pull without more work.
Issues/comments created in Linear with no existing atlas link are ignored (repo routing is
ambiguous org-wide); create in atlas to start syncing.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from ...models.issue import Comment, Issue, IssueState
from ...models.sync_integration import IssueSyncLink, ProjectSyncMapping
from ...models.user import User
from .. import activity_log
from . import engine
from .canonical import CanonicalComment, CanonicalIssue
from .mapping import compute_comment_hash, compute_echo_hash, compute_sync_hash, field_maps_from
from .registry import get_provider

logger = logging.getLogger(__name__)


def _now():
    return datetime.now(timezone.utc)


def _link_by_external(db: Session, provider: str, entity_type: str, external_id) -> Optional[IssueSyncLink]:
    if not external_id:
        return None
    return (db.query(IssueSyncLink)
            .filter(IssueSyncLink.provider == provider,
                    IssueSyncLink.entity_type == entity_type,
                    IssueSyncLink.external_id == external_id)
            .first())


def _mapping(db: Session, repository_id, provider: str) -> Optional[ProjectSyncMapping]:
    return (db.query(ProjectSyncMapping)
            .filter(ProjectSyncMapping.repository_id == repository_id,
                    ProjectSyncMapping.provider == provider,
                    ProjectSyncMapping.enabled.is_(True))
            .first())


def apply_inbound(db: Session, provider_key: str, payload: dict) -> None:
    """Entry point for the inbound Celery task. Parses twice: first with empty maps just to
    route (external ids), then with the resolved repo's maps for correct status translation."""
    provider = get_provider(provider_key)
    probe = provider.parse_webhook(field_maps_from(None), payload)
    if probe is None:
        return
    if probe.entity_type == "issue":
        _apply_issue(db, provider, provider_key, probe.external_id, payload)
    elif probe.entity_type == "comment":
        _apply_comment(db, provider, provider_key, probe.external_id, probe.external_issue_id, payload)


# ── issues ────────────────────────────────────────────────────────────────────────
def _apply_issue(db, provider, provider_key, external_id, payload) -> None:
    link = _link_by_external(db, provider_key, "issue", external_id)
    if link is None:
        return                                    # not an atlas-originated issue → ignore (v1)
    issue = db.query(Issue).filter(Issue.id == link.entity_id).first()
    if issue is None:
        return
    mapping = _mapping(db, issue.repository_id, provider_key)
    if mapping is None or mapping.direction == "push":
        return                                    # unmapped / push-only → ignore inbound
    event = provider.parse_webhook(field_maps_from(mapping), payload)
    canonical = event.canonical_issue if event else None
    if canonical is None:
        return
    if link.echo_hash and compute_echo_hash(canonical) == link.echo_hash:
        return                                    # our own write echoing back → drop
    _apply_issue_fields(db, issue, canonical, mapping)
    # loop break: sync_hash from the ATLAS side (outbound push will now skip); echo_hash from
    # the EXTERNAL side (suppress identical later webhooks, incl. a still-closed remote).
    atlas = engine._canonical_from_issue(issue)
    link.sync_hash = compute_sync_hash(atlas)
    link.echo_hash = compute_echo_hash(canonical)
    link.origin = "external"
    link.last_direction = "inbound"
    link.last_synced_at = _now()
    db.commit()


def _apply_issue_fields(db, issue: Issue, canonical: CanonicalIssue, mapping) -> None:
    if canonical.title and canonical.title != issue.title:
        old, issue.title = issue.title, canonical.title
        activity_log.record_event(db, "title_changed", issue=issue, actor="linear",
                                  old_value=old, new_value=canonical.title)
    if canonical.body is not None and canonical.body != (issue.body or ""):
        issue.body = canonical.body
        activity_log.record_event(db, "body_changed", issue=issue, actor="linear")
    status = canonical.status
    if not status:
        return                                    # unmapped inbound status → leave atlas alone
    if status == "closed":
        _apply_close(db, issue, canonical, mapping)
        return
    if issue.status != status or issue.state != IssueState.OPEN:
        old_status = issue.status
        reopened = issue.state != IssueState.OPEN
        issue.status = status
        issue.state = IssueState.OPEN
        activity_log.record_event(db, "reopened" if reopened else "state_changed",
                                  issue=issue, actor="linear",
                                  old_value=str(old_status), new_value=status)


def _apply_close(db, issue: Issue, canonical: CanonicalIssue, mapping) -> None:
    """Inbound close, gated by ``auto_close_policy`` — the accountability boundary."""
    policy = mapping.auto_close_policy or "human_gated"
    if policy == "ignore":
        return
    if policy == "auto":
        if issue.state != IssueState.CLOSED:
            issue.state = IssueState.CLOSED
            issue.status = "closed"
            activity_log.record_event(db, "closed", issue=issue, actor="linear",
                                      new_value="closed")
        return
    # human_gated (default): surface a durable "ready to close" signal on the timeline;
    # a HUMAN still closes. Never auto-retires work.
    ref = canonical.external_key or canonical.external_id
    activity_log.record_event(
        db, "external_close_suggested", issue=issue, actor="linear", new_value="closed",
        comment=f"{mapping.provider} marked {ref} done — awaiting human close")


# ── comments ────────────────────────────────────────────────────────────────────────
def _resolve_author_id(db, comment: CanonicalComment, fallback):
    email = comment.author.email if comment.author else None
    if email:
        user = db.query(User).filter(User.email == email).first()
        if user is not None:
            return user.id
    return fallback


def _apply_comment(db, provider, provider_key, external_id, external_issue_id, payload) -> None:
    issue_link = _link_by_external(db, provider_key, "issue", external_issue_id)
    if issue_link is None:
        return                                    # parent issue not synced → ignore
    issue = db.query(Issue).filter(Issue.id == issue_link.entity_id).first()
    if issue is None:
        return
    mapping = _mapping(db, issue.repository_id, provider_key)
    if mapping is None or mapping.direction == "push":
        return
    event = provider.parse_webhook(field_maps_from(mapping), payload)
    canonical = event.canonical_comment if event else None
    if canonical is None:
        return
    clink = _link_by_external(db, provider_key, "comment", external_id)
    new_hash = compute_comment_hash(canonical)
    if clink is not None and clink.echo_hash == new_hash:
        return                                    # echo
    if event.action == "removed":
        return                                    # v1: don't delete atlas comments
    if clink is None:
        comment = Comment(issue_id=issue.id,
                          author_id=_resolve_author_id(db, canonical, issue.author_id),
                          body=canonical.body or "")
        db.add(comment)
        db.flush()
        clink = IssueSyncLink(workspace_id=issue_link.workspace_id, provider=provider_key,
                              entity_type="comment", entity_id=comment.id,
                              external_id=external_id, external_url=canonical.external_url)
        db.add(clink)
    else:
        comment = db.query(Comment).filter(Comment.id == clink.entity_id).first()
        if comment is None:
            return
        comment.body = canonical.body or ""
    clink.sync_hash = new_hash
    clink.echo_hash = new_hash
    clink.origin = "external"
    clink.last_direction = "inbound"
    clink.last_synced_at = _now()
    db.commit()
