"""Notification service — sends Slack messages and stores in-app notifications."""

import json
from typing import Optional
from sqlalchemy.orm import Session
from ..core.database import SessionLocal

# In-app notification store (in-memory for now, could be a DB table).
# Scoped per-user: {user_id (str): [notification, ...]}. A None/"" key holds
# notifications that could not be attributed to a specific recipient.
_notifications: dict = {}


def _store_notification(user_id, notification: dict):
    """Append a notification into the per-user store."""
    key = str(user_id) if user_id else ""
    _notifications.setdefault(key, []).append(notification)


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

        # Also store in-app, scoped to each recipient. If we can't attribute a
        # recipient, store under the unattributed bucket so nothing is lost.
        notification = {
            "type": event_type,
            "data": event_data,
            "message": message,
            "read": False,
        }
        recipients = _recipient_ids(event_type, event_data)
        if recipients:
            for uid in recipients:
                _store_notification(uid, dict(notification))
        else:
            _store_notification(None, notification)
    except Exception as e:
        print(f"Notification error: {e}")
    finally:
        db.close()


def get_notifications(user_id=None, limit=50):
    """Get recent in-app notifications, scoped to a specific user.

    When user_id is provided, only that user's notifications are returned. When
    omitted (backward compatible), all notifications across users are returned.
    """
    if user_id is not None:
        items = _notifications.get(str(user_id), [])
        return list(reversed(items[-limit:]))

    combined = []
    for items in _notifications.values():
        combined.extend(items)
    return list(reversed(combined[-limit:]))


def mark_read(index: int, user_id=None):
    """Mark a notification as read (index is into the same ordering as get_notifications)."""
    items = get_notifications(user_id=user_id, limit=10_000)
    if 0 <= index < len(items):
        items[index]["read"] = True
