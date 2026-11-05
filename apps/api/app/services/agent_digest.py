"""Daily digest of agent activity per workspace (docs/agent-readiness-plan.md, M2.5).

Once a day: how many issue changes agents made, which outputs they shipped (PRs / commits / hand-offs,
flagging any built from an outdated input), drafts waiting for a person, questions agents are waiting
on, and changes people undid. Sent to the workspace's Slack channel (when configured and notifications
are on) and to the owner's in-app notifications. Workspaces with no agent activity get nothing.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def build(db: Session, workspace, since: Optional[datetime] = None) -> Optional[dict]:
    """The digest for one workspace over the last day, or None when agents did nothing."""
    from ..models.document import Document
    from ..models.issue import Comment, Issue
    from ..models.issue_event import IssueEvent
    from ..models.issue_file import WorkInput
    from ..models.repository import Repository
    from . import agent_changes, agent_journal
    since = since or _now() - timedelta(days=1)
    repo_ids = [r for (r,) in db.query(Repository.id).filter(Repository.workspace_id == workspace.id).all()]
    if not repo_ids:
        return None
    changes = (db.query(IssueEvent).filter(IssueEvent.repository_id.in_(repo_ids),
                                           IssueEvent.actor_type.in_(agent_changes.AGENT_ACTOR_TYPES),
                                           IssueEvent.created_at >= since).count())
    undone = (db.query(IssueEvent).filter(IssueEvent.repository_id.in_(repo_ids), IssueEvent.undone_at >= since).count())
    outputs = (db.query(WorkInput, Issue).join(Issue, Issue.id == WorkInput.issue_id)
               .filter(Issue.repository_id.in_(repo_ids), WorkInput.updated_at >= since).all())
    stale_outputs = []
    if outputs:
        from . import issue_files
        for wi, issue in outputs:
            heads = issue_files._heads(issue_files.all_versions(db, issue))
            if issue_files._staleness(db, issue, wi, heads)["stale"]:
                stale_outputs.append(f"#{issue.number} {wi.output_kind} {wi.output_ref or ''}".strip())
    drafts = agent_changes.list_changes(db, repo_ids, kind="document")["pending_drafts"]
    waiting = 0
    for c in (db.query(Comment).join(Issue, Issue.id == Comment.issue_id)
              .filter(Issue.repository_id.in_(repo_ids), Comment.kind == "question").all()):
        if agent_journal.q_direction(c.meta) == "to_person" and agent_journal.q_status(c.meta) in ("open", "needs_more"):
            waiting += 1
    if not (changes or outputs or drafts or waiting):
        return None
    from .track_rollup import rollup   # open issues by track, children under their parent (agent-loop §2.3)
    return {"workspace": workspace.slug, "since": since.isoformat(), "issue_changes": changes,
            "outputs": len(outputs), "stale_outputs": stale_outputs, "pending_drafts": len(drafts),
            "questions_waiting": waiting, "undone": undone, "by_track": rollup(db, repo_ids)}


def render(d: dict) -> str:
    lines = [f"*Agent activity in {d['workspace']} (last 24h)*",
             f"• {d['issue_changes']} issue change{'s' if d['issue_changes'] != 1 else ''} by agents"
             + (f" ({d['undone']} undone by people)" if d["undone"] else ""),
             f"• {d['outputs']} PR / commit / hand-off{'s' if d['outputs'] != 1 else ''}"]
    if d["stale_outputs"]:
        lines.append(f"• ⚠️ built from an older input: {', '.join(d['stale_outputs'][:10])}")
    if d["pending_drafts"]:
        lines.append(f"• {d['pending_drafts']} agent draft{'s' if d['pending_drafts'] != 1 else ''} waiting for review")
    if d["questions_waiting"]:
        lines.append(f"• {d['questions_waiting']} question{'s' if d['questions_waiting'] != 1 else ''} from agents waiting on people")
    from .track_rollup import digest_line
    by_track = digest_line(d.get("by_track") or [])
    if by_track:
        lines.append(f"• {by_track}")
    lines.append("Review: Agent changes in the workspace sidebar.")
    return "\n".join(lines)


async def send_all(db: Session) -> int:
    """Build and send today's digest for every workspace with agent activity. Returns how many sent."""
    from ..models.workspace import Workspace
    from . import notifications
    sent = 0
    for ws in db.query(Workspace).all():
        try:
            d = build(db, ws)
            if d is None:
                continue
            text = render(d)
            if ws.slack_webhook_url and ws.notifications_enabled:
                await notifications.send_slack_notification(ws.slack_webhook_url, text, ws.slack_channel)
            notifications.store_notification(db, ws.owner_id, "agent_digest", text, d)
            db.commit()
            sent += 1
        except Exception:
            db.rollback()
            logger.warning("agent digest failed for workspace %s", getattr(ws, "slug", "?"), exc_info=True)
    return sent
