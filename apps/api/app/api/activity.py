"""Unified activity / decision feed (atlas #225).

One tenant-scoped, time-ordered feed merging:
  - governance decisions — entries from the issue activity log (state changes,
    approvals, blocker reports, AC status, force-unlocks, …); actor is a human or agent.
  - agent actions — agent tool calls (``tool_use`` trace events): "the agent decided
    to run tool X".

Read-only. Scoped to the repos the caller can access (never leaks other tenants).
"""
import logging
from datetime import timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import accessible_repo_ids_for_user
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.issue import Issue
from ..models.issue_event import IssueEvent
from ..models.agent_trace import AgentRun, AgentTraceEvent
from ..models.repository import Repository

logger = logging.getLogger(__name__)
router = APIRouter()


def _humanize(event_type: str) -> str:
    return (event_type or "").replace("_", " ").strip().capitalize() or "Event"


@router.get("/feed")
async def activity_feed(
    days: int = Query(7, ge=1, le=90, description="Look-back window in days"),
    source: str = Query("all", pattern="^(all|governance|agent)$"),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Unified activity/decision feed across the caller's repos, newest first.

    ``source`` filters to governance-only, agent-only, or both (default). Each item is
    ``{source, kind, title, detail, actor_name, actor_type, issue_number, run_id, at, repository}``,
    where ``repository`` is ``{owner, name}`` of the project the item happened in (or null).
    """
    repo_ids = accessible_repo_ids_for_user(db, current_user)
    if not repo_ids:
        return {"window_days": days, "items": []}

    since = func.now() - timedelta(days=days)
    items: list[dict] = []

    # Which project each item belongs to, so a client can label and link it ("demo-project · 2h").
    repo_names = {
        rid: {"owner": owner, "name": name}
        for rid, owner, name in (
            db.query(Repository.id, User.username, Repository.name)
            .join(User, User.id == Repository.owner_id)
            .filter(Repository.id.in_(repo_ids))
            .all()
        )
    }

    if source in ("all", "governance"):
        rows = (
            db.query(IssueEvent, Issue.number, User.user_type)
            .join(Issue, Issue.id == IssueEvent.issue_id)
            .outerjoin(User, User.id == IssueEvent.actor_id)
            .filter(
                IssueEvent.repository_id.in_(repo_ids),
                IssueEvent.created_at >= since,
            )
            .order_by(IssueEvent.created_at.desc())
            .limit(limit)
            .all()
        )
        for ev, issue_number, user_type in rows:
            payload = ev.payload or {}
            items.append({
                "source": "governance",
                "kind": ev.event_type,
                "title": _humanize(ev.event_type),
                "detail": payload.get("comment") or payload.get("new_value"),
                "actor_name": ev.actor_name,
                "actor_type": "agent" if user_type == "agent" else "human",
                "issue_number": issue_number,
                "run_id": None,
                "at": str(ev.created_at) if ev.created_at else None,
                "repository": repo_names.get(ev.repository_id),
            })

    if source in ("all", "agent"):
        rows = (
            db.query(AgentTraceEvent, AgentRun.agent_name, AgentRun.repository_id)
            .join(AgentRun, AgentRun.id == AgentTraceEvent.run_id)
            .filter(
                AgentRun.repository_id.in_(repo_ids),
                AgentTraceEvent.type == "tool_use",
                AgentTraceEvent.started_at >= since,
            )
            .order_by(AgentTraceEvent.started_at.desc())
            .limit(limit)
            .all()
        )
        for ev, agent_name, run_repo_id in rows:
            items.append({
                "source": "agent",
                "kind": ev.tool_name or "tool_use",
                "title": f"{agent_name or 'agent'} · {ev.tool_name or 'tool'}",
                "detail": ev.preview,
                "actor_name": agent_name,
                "actor_type": "agent",
                "issue_number": None,
                "run_id": str(ev.run_id),
                "at": str(ev.started_at) if ev.started_at else None,
                "repository": repo_names.get(run_repo_id),
            })

    # Merge newest-first (ISO timestamps sort lexicographically) and cap.
    items.sort(key=lambda i: i["at"] or "", reverse=True)
    return {"window_days": days, "items": items[:limit]}
