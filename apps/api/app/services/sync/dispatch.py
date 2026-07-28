"""Fire-and-forget enqueue helpers for outbound sync — call these from the issue/comment
write paths after commit.

Deliberately swallow enqueue failures: a broker hiccup must never break issue/comment
creation. A dropped enqueue is the accepted v1 gap (see #417) — the future reconcile sweep
or a manual "Resync now" converges it. The deferred import avoids an import cycle
(tasks → engine → models) at app startup.
"""

import logging

logger = logging.getLogger(__name__)


def push_issue(issue_id) -> None:
    try:
        from ...tasks.sync_tasks import push_issue_task
        push_issue_task.delay(str(issue_id))
    except Exception:  # broker down / serialization / etc. — never bubble into the request
        logger.exception("sync: failed to enqueue push_issue for %s", issue_id)


def push_comment(comment_id) -> None:
    try:
        from ...tasks.sync_tasks import push_comment_task
        push_comment_task.delay(str(comment_id))
    except Exception:
        logger.exception("sync: failed to enqueue push_comment for %s", comment_id)


def apply_inbound(provider: str, payload: dict) -> None:
    """Enqueue an inbound webhook payload for application (called from the webhook receiver)."""
    try:
        from ...tasks.sync_tasks import apply_inbound_task
        apply_inbound_task.delay(provider, payload)
    except Exception:
        logger.exception("sync: failed to enqueue apply_inbound (%s)", provider)
