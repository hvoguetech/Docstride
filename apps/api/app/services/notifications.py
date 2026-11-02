"""Notification service — sends Slack messages and stores in-app notifications."""

import json
import logging
import uuid as _uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy.orm import Session
from ..core.database import SessionLocal

logger = logging.getLogger(__name__)


def store_notification(db: Session, user_id, event_type: str, message: str, data: Optional[dict] = None):
    """Save an in-app notification for one person (the ``notifications`` table — durable, shared by
    every API instance). Flushes; the caller commits."""
    from ..models.notification import Notification
    n = Notification(recipient_id=user_id, type=event_type, message=message[:4000],
                     data=json.loads(json.dumps(data or {}, default=str)))
    db.add(n)
    db.flush()
    return n


async def send_slack_notification(webhook_url: str, message: str, channel: Optional[str] = None):
    """Send a message to Slack via webhook."""
    if not webhook_url:
        return

    import urllib.request
    payload = {"text": message}
    if channel:
        payload["channel"] = channel

    try:
        data = json.dumps(payload).encode()
        req = urllib.request.Request(
            webhook_url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        urllib.request.urlopen(req, timeout=5)
    except Exception as e:
        print(f"Slack notification failed: {e}")


def _resolve_workspace(db: Session, event_data: dict):
    """Resolve the Workspace tied to the event's repository.

    Falls back to None (callers degrade gracefully) so a missing workspace
    never crashes notification delivery.
    """
    from ..models.workspace import Workspace
    from ..models.repository import Repository

    repo_id = (event_data.get("repository") or {}).get("id")
    if repo_id:
        repository = db.query(Repository).filter(Repository.id == repo_id).first()
        if repository and getattr(repository, "workspace_id", None):
            ws = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
            if ws:
                return ws
    return None


def _recipient_ids(event_type: str, event_data: dict) -> list:
    """Determine which user ids should receive this in-app notification."""
    if event_type == "issue_assigned":
        assignee = event_data.get("assignee") or {}
        if assignee.get("id"):
            return [assignee["id"]]
    elif event_type == "review_requested":
        ids = event_data.get("reviewer_ids")
        if ids:
            return list(ids)
        reviewer = event_data.get("reviewer") or {}
        if reviewer.get("id"):
            return [reviewer["id"]]
    return []


async def notify_assignment(event_type: str, event_data: dict):
    """Handle assignment/review/etc. events — send Slack notification.

    Events flagged ``quiet`` (e.g. each child of an agent's bulk subtask split) are skipped: the
    batch sends one ``subtasks_created`` message instead (agent work journal, part E)."""
    if event_data.get("quiet"):
        return
    db = SessionLocal()
    try:
        # Get Slack webhook from settings (stored in workspace or env)
        import os
        webhook_url = os.environ.get("SLACK_WEBHOOK_URL", "")

        # Resolve the workspace from the event's repository so the correct
        # Slack webhook/channel is used (was: first workspace in the table).
        workspace = _resolve_workspace(db, event_data)
        if workspace and getattr(workspace, "slack_webhook_url", None):
            webhook_url = workspace.slack_webhook_url

        # Build Slack message based on event type
        actor = event_data.get("actor", {}).get("username", "Someone")

        if event_type == "issue_assigned":
            assignee = event_data.get("assignee", {}).get("username", "unknown")
            issue = event_data.get("issue", {})
            message = f"*{actor}* assigned *{assignee}* to issue #{issue.get('number', '?')}: {issue.get('title', 'Untitled')}"

        elif event_type == "review_requested":
            reviewer = event_data.get("reviewer", {}).get("username", "unknown")
            doc = event_data.get("document", {})
            message = f"*{actor}* requested a review from *{reviewer}* on: {doc.get('title', 'Untitled')}"

        elif event_type == "issue_created":
            issue = event_data.get("issue", {})
            message = f"*{actor}* created issue #{issue.get('number', '?')}: {issue.get('title', 'Untitled')}"

        elif event_type == "document_locked":
            doc = event_data.get("document", {})
            message = f"*{actor}* locked document: {doc.get('title', 'Untitled')}"

        elif event_type == "release_shipped":
            release = event_data.get("release", {})
            message = f"*{actor}* shipped release: {release.get('name', 'Untitled')}"

        elif event_type == "subtasks_created":
            parent = event_data.get("parent", {})
            count = event_data.get("count", 0)
            message = (f"*{actor}* split #{parent.get('number', '?')} {parent.get('title', '')} "
                       f"into {count} subtask{'s' if count != 1 else ''}")

        elif event_type == "work_dispatched":
            count = event_data.get("bead_count", 0)
            doc_title = event_data.get("document_title", "Untitled")
            message = f"*{actor}* dispatched {count} tasks to agents from spec: {doc_title}"

        else:
            message = f"Notification: {event_type}"

        if webhook_url:
            # Check if notifications are enabled
            notifications_enabled = True
            if workspace and hasattr(workspace, 'notifications_enabled'):
                notifications_enabled = workspace.notifications_enabled

            if notifications_enabled:
                slack_channel = None
                if workspace and getattr(workspace, 'slack_channel', None):
                    slack_channel = workspace.slack_channel
                await send_slack_notification(webhook_url, message, slack_channel)

        # Also store in-app for each recipient. Events with no recipient are channel-only (Slack).
        recipients = _recipient_ids(event_type, event_data)
        if recipients:
            try:
                for uid in recipients:
                    store_notification(db, uid, event_type, message, event_data)
                db.commit()
            except Exception:
                db.rollback()
                logger.warning("in-app notification store failed for %s", event_type, exc_info=True)
    except Exception as e:
        print(f"Notification error: {e}")
    finally:
        db.close()


def _serialize(n) -> dict:
    return {"id": str(n.id), "type": n.type, "message": n.message, "data": n.data or {},
            "read": n.read_at is not None, "created_at": n.created_at.isoformat() if n.created_at else None}


def get_notifications(db: Session, user_id, limit: int = 50) -> list[dict]:
    """A person's recent in-app notifications, newest first."""
    from ..models.notification import Notification
    rows = (db.query(Notification).filter(Notification.recipient_id == user_id)
            .order_by(Notification.created_at.desc(), Notification.id).limit(limit).all())
    return [_serialize(n) for n in rows]


def unread_count(db: Session, user_id) -> int:
    from ..models.notification import Notification
    return (db.query(Notification)
            .filter(Notification.recipient_id == user_id, Notification.read_at.is_(None)).count())


def mark_read(db: Session, ref: str, user_id) -> bool:
    """Mark one of the person's notifications read — by id, or (older clients) by its position in
    ``get_notifications``. Returns whether one was found."""
    from ..models.notification import Notification
    n = None
    if ref.isdigit():
        rows = get_notifications(db, user_id, limit=int(ref) + 1)
        ref = rows[int(ref)]["id"] if int(ref) < len(rows) else ""
    try:
        n = (db.query(Notification)
             .filter(Notification.id == _uuid.UUID(ref), Notification.recipient_id == user_id).first())
    except ValueError:
        n = None
    if n is None:
        return False
    if n.read_at is None:
        n.read_at = datetime.now(timezone.utc)
        db.commit()
    return True


def mark_all_read(db: Session, user_id) -> int:
    from ..models.notification import Notification
    count = (db.query(Notification)
             .filter(Notification.recipient_id == user_id, Notification.read_at.is_(None))
             .update({Notification.read_at: datetime.now(timezone.utc)}, synchronize_session=False))
    db.commit()
    return count
