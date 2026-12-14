"""Postgres activity log — record + read issue events (the ``issue_events`` table).

Replaces services/beads.emit_event (Dolt write) and beads_service.get_activity_log
(Dolt read). Events are written in the CALLER's transaction (flush, no commit) so an
event never outlives a rolled-back action and the savepoint test harness can observe it.
"""

from typing import List, Optional

from sqlalchemy.orm import Session

from ..models.issue import Issue
from ..models.issue_event import IssueEvent


def record_event(
    db: Session,
    event_type: str,
    *,
    issue: Optional[Issue] = None,
    repository_id=None,
    bead_ref: Optional[str] = None,
    actor: Optional[str] = None,
    actor_id=None,
    old_value: Optional[str] = None,
    new_value: Optional[str] = None,
    comment: Optional[str] = None,
) -> IssueEvent:
    """Append an activity event. Pass a resolved ``issue`` when available (it backfills
    issue_id / repository_id / bead_external_ref); otherwise pass ``bead_ref`` (+ optional
    ``repository_id``) so the event is still logged for a not-yet-mirrored bead.

    old_value / new_value / comment are folded into the JSONB payload. ``actor`` is the
    raw actor string (e.g. a username or 'platform'); ``actor_id`` the user FK when known.
    """
    if issue is not None:
        issue_id = issue.id
        if repository_id is None:
            repository_id = issue.repository_id
        if bead_ref is None:
            bead_ref = issue.external_ref
    else:
        issue_id = None

    payload = {}
    if old_value is not None:
        payload["old_value"] = old_value
    if new_value is not None:
        payload["new_value"] = new_value
    if comment is not None:
        payload["comment"] = comment

    actor_type, run_id = _attribution(db, actor_id, issue_id)
    event = IssueEvent(
        issue_id=issue_id,
        repository_id=repository_id,
        event_type=event_type,
        actor_id=actor_id,
        actor_name=actor,
        bead_external_ref=str(bead_ref) if bead_ref is not None else None,
        payload=payload or None,
        actor_type=actor_type,
        run_id=run_id,
    )
    db.add(event)
    db.flush()
    if issue is not None:
        # Subscribers: the creator and assignees are subscribed; the others hear about the change.
        from . import issue_subscribers
        issue_subscribers.on_event(db, event_type, issue, actor_id, actor, payload)
    return event


def _attribution(db: Session, actor_id, issue_id):
    """(actor_type, run_id) for an event. The acting user is already in this request's session, so
    the API-key mark set by the auth middleware is visible here. Never fails the write."""
    if not actor_id:
        return None, None
    try:
        from ..core.actors import is_agent_account, via_api_key
        from ..models.user import User
        u = db.get(User, actor_id)
        if u is None:
            return None, None
        if is_agent_account(u):
            kind = "agent"
        elif via_api_key(u):
            kind = "api_key"
        else:
            return "human", None
        from ..models.agent_trace import AgentRun
        q = db.query(AgentRun.id).filter(AgentRun.agent_user_id == actor_id, AgentRun.status == "running")
        if issue_id is not None:
            q = q.filter(AgentRun.issue_id == issue_id)
        run = q.order_by(AgentRun.started_at.desc()).first()
        return kind, (run[0] if run else None)
    except Exception:  # pragma: no cover - attribution is best-effort
        return None, None


def get_activity(
    db: Session,
    *,
    issue_id=None,
    repository_id=None,
    limit: int = 50,
) -> List[dict]:
    """Newest-first activity, optionally scoped to one issue or one repository. Returns
    dicts shaped for the existing UI readers (event_type/actor/issue_title/old/new/comment)."""
    q = db.query(IssueEvent, Issue.title).outerjoin(
        Issue, Issue.id == IssueEvent.issue_id
    )
    if issue_id is not None:
        q = q.filter(IssueEvent.issue_id == issue_id)
    if repository_id is not None:
        q = q.filter(IssueEvent.repository_id == repository_id)
    # IssueEvent.id is a deterministic (if arbitrary) secondary key: events emitted in one
    # transaction share created_at (transaction-start now()), so without it their relative
    # order would be nondeterministic.
    q = q.order_by(IssueEvent.created_at.desc(), IssueEvent.id.desc()).limit(int(limit))

    out = []
    for event, issue_title in q.all():
        payload = event.payload or {}
        out.append(
            {
                "id": str(event.id),
                "event_type": event.event_type,
                "actor": event.actor_name,
                "actor_id": str(event.actor_id) if event.actor_id else None,
                # issue_id mirrors the old Dolt shape (a bead id string); fall back to the
                # raw bead ref when the event has no Postgres issue.
                "issue_id": str(event.issue_id) if event.issue_id else event.bead_external_ref,
                "bead_id": event.bead_external_ref,
                "issue_title": issue_title or "",
                "old_value": payload.get("old_value"),
                "new_value": payload.get("new_value"),
                "comment": payload.get("comment"),
                # human | agent | api_key, the run, and whether a person undid it (agent-readiness M2)
                "actor_type": event.actor_type,
                "run_id": str(event.run_id) if event.run_id else None,
                "undone_at": event.undone_at.isoformat() if event.undone_at else None,
                "created_at": event.created_at.isoformat() if event.created_at else "",
            }
        )
    return out
