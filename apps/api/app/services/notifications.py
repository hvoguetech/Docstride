"""Notification service — sends Slack messages and stores in-app notifications."""

import json
from typing import Optional
from sqlalchemy.orm import Session
from ..core.database import SessionLocal

# In-app notification store (in-memory for now, could be a DB table)
_notifications = []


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


async def notify_assignment(event_type: str, event_data: dict):
    """Handle assignment events — send Slack notification."""
    db = SessionLocal()
    try:
        # Get Slack webhook from settings (stored in workspace or env)
        import os
        webhook_url = os.environ.get("SLACK_WEBHOOK_URL", "")

        # Also check workspace settings
        from ..models.workspace import Workspace
        workspace = db.query(Workspace).first()
        if workspace and hasattr(workspace, 'slack_webhook_url') and workspace.slack_webhook_url:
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
                if workspace and hasattr(workspace, 'slack_channel') and workspace.slack_channel:
                    slack_channel = workspace.slack_channel
                await send_slack_notification(webhook_url, message, slack_channel)

        # Also store in-app
        _notifications.append({
            "type": event_type,
            "data": event_data,
            "message": message,
            "read": False,
        })
    except Exception as e:
        print(f"Notification error: {e}")
    finally:
        db.close()


def get_notifications(limit=50):
    """Get recent in-app notifications."""
    return list(reversed(_notifications[-limit:]))


def mark_read(index: int):
    """Mark a notification as read."""
    if 0 <= index < len(_notifications):
        _notifications[index]["read"] = True
