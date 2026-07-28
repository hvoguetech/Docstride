"""Outbound sync engine — push atlas Issue/Comment changes to the external tracker. P2 #415.

Provider-agnostic: a change is pushed to every enabled ``ProjectSyncMapping`` on the
issue's repository (P2 ships Linear; P5 adds Jira on the same path). The durable
invariants:

- **Idempotent**: each push recomputes the canonical ``sync_hash`` and skips when it equals
  the stored one, so redelivered Celery tasks (``acks_late``) and no-op edits don't re-push.
- **Echo substrate**: every write stamps ``sync_hash`` + ``origin='atlas'`` + ``last_synced_at``
  on the ``IssueSyncLink`` — exactly what P3's inbound echo-suppression and a later reconcile
  sweep read.

Known v1 limitation (accepted — see #417): create-then-commit is a dual write. If the
worker dies in the ~ms between a successful Linear create and the link commit, a retry
re-creates the remote issue (no client idempotency key on Linear's mutation). Rare; the
manual "Resync now" + a future reconcile converge it.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from ...models.issue import Comment, Issue
from ...models.repository import Repository
from ...models.sync_integration import IssueSyncLink, ProjectSyncMapping
from .. import linear_install
from .canonical import CanonicalComment, CanonicalIssue, CanonicalUserRef
from .mapping import compute_comment_hash, compute_echo_hash, compute_sync_hash, field_maps_from
from .registry import get_provider

logger = logging.getLogger(__name__)


def _as_uuid(value) -> Optional[uuid.UUID]:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _now():
    return datetime.now(timezone.utc)


def _canonical_from_issue(issue: Issue) -> CanonicalIssue:
    return CanonicalIssue(
        title=issue.title or "",
        body=issue.body or "",
        status=issue.status or "open",
        priority=(issue.priority.value if issue.priority is not None else "normal"),
        type=issue.type or "task",
        assignees=[CanonicalUserRef(email=u.email) for u in (issue.assignees or []) if u.email],
        labels=[l.name for l in (issue.labels or [])],
    )


def _workspace_id(db: Session, issue: Issue):
    repo = db.query(Repository).filter(Repository.id == issue.repository_id).first()
    return repo.workspace_id if repo else None


def _token_for(db: Session, workspace_id, provider: str) -> Optional[str]:
    """Resolve the outbound token for a provider (P2: Linear; P5 adds Jira)."""
    if provider == "linear":
        return linear_install.access_token(db, workspace_id)
    logger.warning("sync: no token resolver for provider %s", provider)
    return None


def _enabled_mappings(db: Session, repository_id) -> list[ProjectSyncMapping]:
    return (db.query(ProjectSyncMapping)
            .filter(ProjectSyncMapping.repository_id == repository_id,
                    ProjectSyncMapping.enabled.is_(True))
            .all())


def _get_link(db: Session, provider: str, entity_type: str, entity_id) -> Optional[IssueSyncLink]:
    return (db.query(IssueSyncLink)
            .filter(IssueSyncLink.provider == provider,
                    IssueSyncLink.entity_type == entity_type,
                    IssueSyncLink.entity_id == entity_id)
            .first())


# ── issues ────────────────────────────────────────────────────────────────────────
def push_issue(db: Session, issue_id) -> None:
    """Push an atlas issue to every enabled mapping on its repo. No-op when unmapped."""
    iid = _as_uuid(issue_id)
    issue = db.query(Issue).filter(Issue.id == iid).first() if iid else None
    if issue is None:
        return
    workspace_id = _workspace_id(db, issue)
    if workspace_id is None:
        return
    for mapping in _enabled_mappings(db, issue.repository_id):
        if mapping.direction == "pull":            # inbound-only mapping
            continue
        _push_issue_to(db, issue, mapping, workspace_id)


def _push_issue_to(db: Session, issue: Issue, mapping: ProjectSyncMapping, workspace_id) -> None:
    token = _token_for(db, workspace_id, mapping.provider)
    if not token:
        logger.info("sync push_issue %s: %s not connected for ws %s",
                    issue.id, mapping.provider, workspace_id)
        return
    provider = get_provider(mapping.provider)
    maps = field_maps_from(mapping)
    canonical = _canonical_from_issue(issue)
    new_hash = compute_sync_hash(canonical)
    link = _get_link(db, mapping.provider, "issue", issue.id)
    if link is not None and link.sync_hash == new_hash:
        return                                     # unchanged since last sync → idempotent no-op
    if link is None:
        ref = provider.create_issue(token, maps, mapping.external_project_id, canonical)
        link = IssueSyncLink(workspace_id=workspace_id, provider=mapping.provider,
                             entity_type="issue", entity_id=issue.id,
                             external_id=ref.external_id, external_key=ref.external_key,
                             external_url=ref.external_url)
        db.add(link)
    else:
        provider.update_issue(token, maps, mapping.external_project_id, link.external_id, canonical)
    link.sync_hash = new_hash
    link.echo_hash = compute_echo_hash(canonical)
    link.origin = "atlas"
    link.last_direction = "outbound"
    link.last_synced_at = _now()
    db.commit()


# ── comments ────────────────────────────────────────────────────────────────────────
def push_comment(db: Session, comment_id) -> None:
    """Push an atlas comment to every enabled mapping on its issue's repo."""
    cid = _as_uuid(comment_id)
    comment = db.query(Comment).filter(Comment.id == cid).first() if cid else None
    if comment is None:
        return
    issue = db.query(Issue).filter(Issue.id == comment.issue_id).first()
    if issue is None:
        return
    workspace_id = _workspace_id(db, issue)
    if workspace_id is None:
        return
    for mapping in _enabled_mappings(db, issue.repository_id):
        if mapping.direction == "pull":
            continue
        _push_comment_to(db, comment, issue, mapping, workspace_id)


def _push_comment_to(db: Session, comment: Comment, issue: Issue,
                     mapping: ProjectSyncMapping, workspace_id) -> None:
    token = _token_for(db, workspace_id, mapping.provider)
    if not token:
        return
    # The remote comment needs its parent issue to exist remotely first.
    issue_link = _get_link(db, mapping.provider, "issue", issue.id)
    if issue_link is None:
        _push_issue_to(db, issue, mapping, workspace_id)
        issue_link = _get_link(db, mapping.provider, "issue", issue.id)
        if issue_link is None:
            return
    provider = get_provider(mapping.provider)
    author_email = comment.author.email if getattr(comment, "author", None) else None
    canonical = CanonicalComment(
        body=comment.body or "",
        author=CanonicalUserRef(email=author_email) if author_email else None)
    new_hash = compute_comment_hash(canonical)
    link = _get_link(db, mapping.provider, "comment", comment.id)
    if link is not None and link.sync_hash == new_hash:
        return
    if link is None:
        ref = provider.create_comment(token, issue_link.external_id, canonical)
        link = IssueSyncLink(workspace_id=workspace_id, provider=mapping.provider,
                             entity_type="comment", entity_id=comment.id,
                             external_id=ref.external_id, external_url=ref.external_url)
        db.add(link)
    else:
        provider.update_comment(token, link.external_id, canonical)
    link.sync_hash = new_hash
    link.echo_hash = new_hash          # comment body round-trips → same hash both ways
    link.origin = "atlas"
    link.last_direction = "outbound"
    link.last_synced_at = _now()
    db.commit()
