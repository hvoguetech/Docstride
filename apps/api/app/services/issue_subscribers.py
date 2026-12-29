"""Issue subscribers (models/issue_subscriber.py): who hears about changes to an issue, and telling them.

Subscribed automatically (people only — agents are never subscribed):
* the person who creates the issue,
* whoever is assigned to it,
* whoever is @mentioned in its description or a comment,
* whoever comments on it.
Anyone who can open the issue can also subscribe or unsubscribe themselves, or add and remove others. Removing
someone only lasts until they're subscribed again (assigned, mentioned, commenting).

Notified (in-app, the Inbox's notifications) about comments, status changes (closing and reopening, agent and
phase moves included), assignee changes and other edits (title, description, type, priority, labels, milestone,
release). Never about their own change; someone @mentioned in a comment gets the mention instead of a second
notification for it.

Everything here runs inside the caller's transaction and never breaks the caller's change: failures are logged
and dropped (a savepoint keeps the caller's work).
"""
from __future__ import annotations

import logging
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from ..core.actors import is_agent_account
from ..models.issue_subscriber import IssueSubscriber

logger = logging.getLogger(__name__)

NOTIFY_TYPE = "issue_update"

# Issue history events that notify subscribers, and how each reads ("alice <verb> #12 Title").
EVENT_TEXT = {
    "closed": "closed",
    "reopened": "reopened",
    "state_changed": "changed the state of",
    "status_changed": "changed the status of",
    "assigned": "changed the assignees of",
    "labeled": "changed the labels of",
    "priority_changed": "changed the priority of",
    "due_date_changed": "changed the due date of",
    "estimate_changed": "changed the estimate of",
    "milestoned": "changed the milestone of",
    "release_changed": "changed the release of",
    "title_changed": "renamed",
    "body_changed": "edited the description of",
    "type_changed": "changed the type of",
    "blocker_reported": "reported a blocker on",
}


# ── who is subscribed ──────────────────────────────────────────────────────────

def subscribers(db: Session, issue_id) -> list[IssueSubscriber]:
    return (db.query(IssueSubscriber).filter(IssueSubscriber.issue_id == issue_id)
            .order_by(IssueSubscriber.created_at).all())


def is_subscribed(db: Session, issue_id, user_id) -> bool:
    return db.query(IssueSubscriber.id).filter(IssueSubscriber.issue_id == issue_id,
                                               IssueSubscriber.user_id == user_id).first() is not None


def subscribe(db: Session, issue, user, reason: str, added_by=None) -> Optional[IssueSubscriber]:
    """Subscribe ``user`` (a person; agents are skipped). Idempotent: an existing subscription is kept as is.
    Returns the new row, or None when nothing was added."""
    if user is None or is_agent_account(user) or issue is None or issue.id is None:
        return None
    if is_subscribed(db, issue.id, user.id):
        return None
    row = IssueSubscriber(issue_id=issue.id, user_id=user.id, reason=reason,
                          added_by_id=getattr(added_by, "id", None))
    db.add(row)
    db.flush()
    return row


def unsubscribe(db: Session, issue, user_id) -> bool:
    n = (db.query(IssueSubscriber)
         .filter(IssueSubscriber.issue_id == issue.id, IssueSubscriber.user_id == user_id)
         .delete(synchronize_session=False))
    db.flush()
    return bool(n)


def subscribe_many(db: Session, issue, users: Iterable, reason: str) -> None:
    for u in users:
        subscribe(db, issue, u, reason)


# ── telling them ───────────────────────────────────────────────────────────────

def _ref(issue) -> dict:
    repo = issue.repository
    owner = repo.owner.username if repo is not None and repo.owner is not None else None
    from . import repo_identifier
    link = repo_identifier.issue_path(issue, owner, repo.name if repo is not None else None)
    return {
        "issue": {"id": str(issue.id), "number": issue.number, "title": issue.title},
        "repository": {"id": str(repo.id), "owner": owner, "name": repo.name} if repo is not None else None,
        "link": link,
    }


def notify(db: Session, issue, actor_id, actor_name: Optional[str], kind: str, text: str,
           detail: Optional[str] = None, exclude: Iterable = ()) -> int:
    """One in-app notification to each subscriber of ``issue`` except the actor and ``exclude``. Returns how
    many were sent."""
    from .notifications import store_notification
    skip = {actor_id, *exclude}
    sent = 0
    who = actor_name if actor_name and actor_name != "platform" else "Docstride"
    message = f"{who} {text} #{issue.number} {issue.title}" + (f": {detail}" if detail else "")
    data = {**_ref(issue), "kind": kind, "actor": {"id": str(actor_id) if actor_id else None, "username": actor_name},
            "detail": detail}
    for s in subscribers(db, issue.id):
        if s.user_id in skip:
            continue
        store_notification(db, s.user_id, NOTIFY_TYPE, message, data)
        sent += 1
    return sent


def _status_label(db: Session, issue, key: Optional[str]) -> Optional[str]:
    from .repo_statuses import label_of
    return label_of(db, issue.repository_id, key) if key else key


def on_event(db: Session, event_type: str, issue, actor_id, actor_name: Optional[str], payload: dict) -> None:
    """Called for every issue history event (services/activity_log.record_event): subscribes the creator and
    assignees, and notifies subscribers of the changes in EVENT_TEXT."""
    if issue is None:
        return
    try:
        with db.begin_nested():
            if event_type == "created":
                subscribe(db, issue, issue.author, "creator")
                subscribe_many(db, issue, issue.assignees, "assignee")
                return
            if event_type == "assigned":
                subscribe_many(db, issue, issue.assignees, "assignee")
            text = EVENT_TEXT.get(event_type)
            if not text:
                return
            old, new = payload.get("old_value"), payload.get("new_value")
            if event_type == "status_changed":
                old, new = _status_label(db, issue, old), _status_label(db, issue, new)
            detail = None
            if event_type in ("body_changed",):
                detail = None
            elif event_type == "blocker_reported":
                detail = payload.get("comment")
            elif old is not None or new is not None:
                detail = f"{old or 'none'} → {new or 'none'}" if old is not None else str(new)
            notify(db, issue, actor_id, actor_name, event_type, text, detail)
    except Exception:
        logger.warning("issue subscribers: %s on issue %s failed", event_type, getattr(issue, "id", None),
                       exc_info=True)


def on_comment(db: Session, issue, comment, author) -> None:
    """A comment was added: subscribe the commenter and the people it @mentions, then notify the other
    subscribers (the @mentioned get the mention instead)."""
    try:
        with db.begin_nested():
            from .mentions import resolve_mentioned_users
            mentioned = resolve_mentioned_users(db, comment.body, issue.repository, exclude_user_id=author.id)
            subscribe(db, issue, author, "commenter")
            subscribe_many(db, issue, mentioned, "mention")
            body = " ".join((comment.body or "").split())
            notify(db, issue, author.id, author.username, "commented", "commented on",
                   body[:140] + ("…" if len(body) > 140 else ""), exclude=[u.id for u in mentioned])
    except Exception:
        logger.warning("issue subscribers: comment on issue %s failed", getattr(issue, "id", None), exc_info=True)


def on_mentions(db: Session, source_type: str, source_id, user_ids: Iterable) -> None:
    """New @mentions in an issue's description or comment subscribe the people mentioned."""
    user_ids = list(user_ids)
    if not user_ids or source_type not in ("issue_body", "issue_comment"):
        return
    try:
        with db.begin_nested():
            from ..models.issue import Comment, Issue
            from ..models.user import User
            issue_id = source_id
            if source_type == "issue_comment":
                c = db.get(Comment, source_id)
                issue_id = c.issue_id if c is not None else None
            issue = db.get(Issue, issue_id) if issue_id else None
            if issue is None:
                return
            subscribe_many(db, issue, db.query(User).filter(User.id.in_(user_ids)).all(), "mention")
    except Exception:
        logger.warning("issue subscribers: mention subscribe failed", exc_info=True)
