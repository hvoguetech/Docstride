"""Setting an issue's status, and remembering who set it.

Every change of ``issues.status`` goes through ``set_status`` so the issue knows who last set it:

* ``person`` — someone picked the status (the status picker, a board drag, the issues API by a person,
  closing / reopening the issue).
* ``agent``  — an agent's own action (claiming, reporting a blocker, handing off, asking a question).
* ``auto``   — the workflow moved it (a hand-off a person made, sending work back, unblocking, a run ending
  or being reaped, a new round, an external sync).

The board shows a person icon or a robot icon from this, and the issue page says who and when.

Person-set wins: while an issue is open and sits in one of its repository's *custom* statuses because a person
put it there, agent and auto moves leave the status alone (they still do everything else, and closing still
closes). Predefined statuses keep moving with the work, so the review queue (Dev done) and the agents'
"what's next" keep working.
"""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session, object_session

from ..core.actors import is_agent_account

PERSON, AGENT, AUTO = "person", "agent", "auto"
SOURCES = (PERSON, AGENT, AUTO)


def source_of(actor, *, chosen: bool = False) -> str:
    """``chosen``: the actor picked this status themselves (not a side effect of another action)."""
    if actor is None:
        return AUTO
    if is_agent_account(actor):
        return AGENT
    return PERSON if chosen else AUTO


def _custom_keys(db: Session, repository_id) -> set:
    from ..models.repository_status import RepositoryStatus
    return {k for (k,) in db.query(RepositoryStatus.key).filter(
        RepositoryStatus.repository_id == repository_id, RepositoryStatus.predefined.is_(False))}


def protected(db: Session, issue) -> bool:
    """A person put this open issue in a custom status: agent / auto moves leave it there."""
    if issue.status_source != PERSON or not issue.status:
        return False
    state = issue.state.value if hasattr(issue.state, "value") else str(issue.state or "")
    if state == "closed":
        return False
    return issue.status in _custom_keys(db, issue.repository_id)


def set_status(db: Session, issue, new: str, *, actor=None, source: Optional[str] = None,
               note: Optional[str] = None, record: bool = True, force: bool = False) -> bool:
    """Set ``issue.status`` to ``new`` and remember who set it. Returns whether it changed.

    ``source`` defaults from ``actor`` (an agent → agent, a person → auto, nobody → auto); pass ``PERSON``
    when the person chose the status. Agent / auto moves skip a status a person chose (see ``protected``)
    unless ``force`` or ``new`` is closed. ``record`` adds a "status_changed" event to the issue's history
    (pass False where the caller records its own event for the change)."""
    db = db or object_session(issue)
    source = source or source_of(actor)
    old = issue.status
    if old == new:
        return False
    if source != PERSON and not force and new != "closed" and db is not None and protected(db, issue):
        return False
    issue.status = new
    issue.status_source = source
    issue.status_set_by_id = getattr(actor, "id", None)
    issue.status_set_at = datetime.now(timezone.utc)
    issue.status_note = (note or "")[:200] or None
    if record and db is not None:
        from . import activity_log
        # Status keys (not names), like every status_changed event: undo puts old_value back as the status,
        # and the issue page shows the repository's names for them.
        activity_log.record_event(
            db, "status_changed", issue=issue, repository_id=issue.repository_id,
            actor=getattr(actor, "username", None) or "platform", actor_id=getattr(actor, "id", None),
            old_value=old, new_value=new, comment=note,
        )
    return True
