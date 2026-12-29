"""Review and undo agent work (docs/agent-readiness-plan.md, M2).

* ``list_changes`` — the "Agent changes" feed for a workspace: issue changes made by agents (agent
  accounts or API keys) and document revisions / pending drafts written by agent accounts, newest
  first, each with the run it came from and whether it can be undone.
* ``undo`` — a person reverts one issue change from its event. Only changes that recorded their
  before/after value can be undone, and only if the field still holds what the change set (otherwise
  409 — someone changed it since). The revert is its own event (``change_undone``) pointing back.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ..core.actors import require_human
from ..models.issue import Issue, IssuePriority, Label
from ..models.issue_event import IssueEvent
from . import activity_log

AGENT_ACTOR_TYPES = ("agent", "api_key")
# Bookkeeping events that are shown elsewhere (Work card, Team card) — hidden from the feed unless asked.
ROUTINE_EVENTS = ("created", "plan_updated", "plan_step_updated", "question_asked", "question_answered",
                  "question_resolved", "question_follow_up", "run_started", "run_completed", "subtasks_created",
                  "claim_released", "claimed", "file_uploaded", "pr_linked", "commit_linked")
_NONE = "(none)"


def _iso(dt) -> Optional[str]:
    return dt.isoformat() if dt else None


def _names(items) -> str:
    return ", ".join(sorted(items)) or _NONE


def _split(v: Optional[str]) -> list[str]:
    if not v or v == _NONE:
        return []
    return [x.strip() for x in v.split(",") if x.strip()]


# event_type → (read the field as the audit trail wrote it, write it back from that string)
def _get_priority(i: Issue):
    return str(i.priority.value) if i.priority else None


def _set_priority(db, i: Issue, v):
    i.priority = IssuePriority(v) if v else None


def _set_assignees(db, i: Issue, v):
    from ..models.user import User
    names = _split(v)
    users = db.query(User).filter(User.username.in_(names)).all() if names else []
    if len(users) != len(names):
        raise HTTPException(status_code=409, detail="A previous assignee no longer exists — change it by hand")
    i.assignees = users


def _set_labels(db, i: Issue, v):
    names = _split(v)
    labels = (db.query(Label).filter(Label.repository_id == i.repository_id, Label.name.in_(names)).all()
              if names else [])
    if len(labels) != len(names):
        raise HTTPException(status_code=409, detail="A previous label no longer exists — change it by hand")
    i.labels = labels


def _set_status(db, i: Issue, v):
    # An undo is a person putting the status back: it shows as theirs (services/issue_status.py).
    from .issue_status import PERSON, set_status
    set_status(db, i, v or "open", source=PERSON, record=False, force=True)


def _set_milestone(db, i: Issue, v):
    i.milestone_id = v or None


UNDOABLE = {
    "due_date_changed": (lambda i: i.due_date.isoformat() if i.due_date else None,
                         lambda db, i, v: setattr(i, "due_date", date.fromisoformat(v) if v else None)),
    "estimate_changed": (lambda i: str(i.estimate) if i.estimate is not None else None,
                         lambda db, i, v: setattr(i, "estimate", int(v) if v else None)),
    "title_changed": (lambda i: i.title, lambda db, i, v: setattr(i, "title", v or i.title)),
    "body_changed": (lambda i: i.body, lambda db, i, v: setattr(i, "body", v)),
    "type_changed": (lambda i: i.type, lambda db, i, v: setattr(i, "type", v)),
    "priority_changed": (_get_priority, _set_priority),
    "status_changed": (lambda i: i.status, lambda db, i, v: _set_status(db, i, v)),
    "milestoned": (lambda i: str(i.milestone_id) if i.milestone_id else None, _set_milestone),
    "assigned": (lambda i: _names(a.username for a in i.assignees), _set_assignees),
    "labeled": (lambda i: _names(l.name for l in i.labels), _set_labels),
}


def undoable(ev: IssueEvent) -> bool:
    p = ev.payload or {}
    return (ev.event_type in UNDOABLE and ev.issue_id is not None and ev.undone_at is None
            and ev.undo_of_id is None and ("old_value" in p or "new_value" in p))


def undo(db: Session, event_id: str, user) -> dict:
    """Revert one issue change. Human-only; 409 when it can't be undone or the field moved on."""
    require_human(user, "Only a person can undo a change")
    ev = db.query(IssueEvent).filter(IssueEvent.id == event_id).first()
    if ev is None:
        raise HTTPException(status_code=404, detail="Change not found")
    if ev.undone_at is not None:
        raise HTTPException(status_code=409, detail="That change was already undone")
    if not undoable(ev):
        raise HTTPException(status_code=409, detail="This kind of change can't be undone here")
    issue = db.query(Issue).filter(Issue.id == ev.issue_id).first()
    if issue is None:
        raise HTTPException(status_code=404, detail="Issue not found")
    from ..core.access import ensure_repo_access
    ensure_repo_access(issue.repository, user, db)

    get, put = UNDOABLE[ev.event_type]
    p = ev.payload or {}
    old, new = p.get("old_value"), p.get("new_value")
    current = get(issue)
    if (current or None) != (new or None) and not (current == _NONE and new in (None, _NONE)):
        raise HTTPException(status_code=409, detail={
            "message": "The field has changed since — undo would overwrite a newer change",
            "current": current, "change_set": new})
    put(db, issue, old)
    ev.undone_at, ev.undone_by_id = datetime.now(timezone.utc), user.id
    revert = activity_log.record_event(
        db, "change_undone", issue=issue, actor=user.username, actor_id=user.id,
        old_value=new, new_value=old,
        comment=f"Undid {ev.event_type.replace('_', ' ')} by {ev.actor_name or 'someone'}")
    revert.undo_of_id = ev.id
    db.commit()
    return {"undone": str(ev.id), "event_type": ev.event_type, "issue_number": issue.number,
            "restored": old, "revert_event": str(revert.id)}


# ── policy: agent edits land as drafts ─────────────────────────────────────────


def drafts_required(db: Session, document, repository=None) -> bool:
    """True when the document's workspace makes agent edits land as drafts."""
    from ..models.workspace import Workspace
    ws_id = getattr(document, "workspace_id", None) or getattr(repository, "workspace_id", None)
    if ws_id is None:
        return False
    return bool(db.query(Workspace.agent_edits_as_drafts).filter(Workspace.id == ws_id).scalar())


def ensure_may_publish(db: Session, document, repository, user) -> None:
    """With the drafts policy on, only a person may publish (agents stage, people release)."""
    from ..core.actors import acts_as_agent
    if acts_as_agent(user) and drafts_required(db, document, repository):
        raise HTTPException(status_code=403, detail=(
            "This workspace makes agent edits land as drafts — a person reviews and publishes them "
            "(Agent changes)."))


# ── feed ────────────────────────────────────────────────────────────────────────


def _event_item(ev: IssueEvent, issue_number, repo, issue_title=None) -> dict:
    p = ev.payload or {}
    owner, repo_name = repo or (None, None)
    return {"kind": "issue_change", "id": str(ev.id), "event_type": ev.event_type,
            "actor": ev.actor_name, "actor_type": ev.actor_type,
            "run_id": str(ev.run_id) if ev.run_id else None,
            "owner": owner, "repository": repo_name, "issue_number": issue_number, "issue_title": issue_title,
            "old_value": p.get("old_value"), "new_value": p.get("new_value"), "comment": p.get("comment"),
            "at": _iso(ev.created_at), "undoable": undoable(ev),
            "undone_at": _iso(ev.undone_at)}


def list_changes(db: Session, repo_ids: list, *, repository_id=None, agent: Optional[str] = None,
                 kind: Optional[str] = None, since: Optional[datetime] = None, limit: int = 100,
                 include_routine: bool = False) -> dict:
    """Agent-made changes across the given repos, newest first."""
    from ..models.document import Document, DocumentRevision
    from ..models.repository import Repository
    from ..models.user import User
    if repository_id is not None:
        repo_ids = [r for r in repo_ids if str(r) == str(repository_id)]
    items: list[dict] = []
    if not repo_ids:
        return {"items": [], "pending_drafts": []}
    names = {rid: (owner, name) for rid, owner, name in
             db.query(Repository.id, User.username, Repository.name)
             .join(User, User.id == Repository.owner_id).filter(Repository.id.in_(repo_ids)).all()}

    if kind in (None, "", "issue"):
        q = (db.query(IssueEvent, Issue.number, Issue.title)
             .outerjoin(Issue, Issue.id == IssueEvent.issue_id)
             .filter(IssueEvent.repository_id.in_(repo_ids), IssueEvent.actor_type.in_(AGENT_ACTOR_TYPES)))
        if not include_routine:
            q = q.filter(IssueEvent.event_type.notin_(ROUTINE_EVENTS))
        if agent:
            q = q.filter(IssueEvent.actor_name == agent)
        if since is not None:
            q = q.filter(IssueEvent.created_at >= since)
        for ev, number, title in q.order_by(IssueEvent.created_at.desc()).limit(limit).all():
            items.append(_event_item(ev, number, names.get(ev.repository_id), title))

    pending: list[dict] = []
    if kind in (None, "", "document"):
        from ..core.actors import agent_account_clause
        agents = db.query(User.id, User.username).filter(agent_account_clause(User))
        agent_ids = {uid: un for uid, un in agents.all() if not agent or un == agent}
        if agent_ids:
            rq = (db.query(DocumentRevision, Document)
                  .join(Document, Document.id == DocumentRevision.document_id)
                  .filter(Document.repository_id.in_(repo_ids), DocumentRevision.editor_id.in_(list(agent_ids))))
            if since is not None:
                rq = rq.filter(DocumentRevision.created_at >= since)
            for rev, doc in rq.order_by(DocumentRevision.created_at.desc()).limit(limit).all():
                is_draft = doc.draft_revision_id == rev.id
                item = {"kind": "document_draft" if is_draft else "document_revision", "id": str(rev.id),
                        "document_id": str(doc.id), "title": doc.title,
                        "revision_number": rev.revision_number, "summary": rev.summary,
                        "actor": agent_ids.get(rev.editor_id), "actor_type": "agent",
                        "repository": (names.get(doc.repository_id) or (None, None))[1],
                        "at": _iso(rev.created_at),
                        "undoable": False}
                items.append(item)
                if is_draft:
                    pending.append(item)
    items.sort(key=lambda x: x["at"] or "", reverse=True)
    agents_seen = sorted({n for (n,) in db.query(IssueEvent.actor_name)
                          .filter(IssueEvent.repository_id.in_(repo_ids), IssueEvent.actor_type.in_(AGENT_ACTOR_TYPES),
                                  IssueEvent.actor_name.isnot(None)).distinct().all()})
    return {"items": items[:limit], "pending_drafts": pending, "agents": agents_seen}
