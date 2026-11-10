"""Issue Details, derived (docs/issue-details-redesign.md). Mounted at /repos/{owner}/{repo}/issues.

``GET /{n}/next`` is what the new issue page (and agents, via ``get_issue_next``) read: the stage,
the owner-tagged to-do ledger, the close gate and the people. The actions a person takes from the
ledger that don't already have a route live here too: route to an agent, nudge, send back, unblock.
(Answer / pick up / release / close reuse the questions, lock, unlock and update routes.)"""

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..services import issue_next
from ..core.issue_lock import lock_issue

router = APIRouter()


def _issue(owner: str, repo: str, number: int, db: Session, user: User):
    from .issues import _get_issue_or_404
    return _get_issue_or_404(owner, repo, number, db, user)


@router.get("/{number}/next")
async def get_next(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user_or_api_key)):
    """Whose turn it is, for what, and what unblocks the next person — derived, nothing hand-maintained."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    return issue_next.next_view(db, issue, repository, current_user)


class RouteIn(BaseModel):
    agent: Optional[str] = Field(None, max_length=80, description="agent username; null to un-route")


class HandToIn(BaseModel):
    username: Optional[str] = Field(None, max_length=80, description="a person or an agent; null to un-route")


class SendBackIn(BaseModel):
    reason: str = Field(..., min_length=1, max_length=4000)


@router.post("/{number}/next/route")
async def route_issue(owner: str, repo: str, number: int, data: RouteIn, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    """Route the issue to an agent (it's reserved for that agent) — or un-route it."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    issue_next.route(db, issue, repository, current_user, data.agent)
    from ..services import rounds
    await rounds.flush_events(db, repository, current_user)
    return issue_next.next_view(db, issue, repository, current_user)


@router.post("/{number}/next/hand-to")
async def hand_to(owner: str, repo: str, number: int, data: HandToIn, db: Session = Depends(get_db),
                  current_user: User = Depends(get_current_user)):
    """Hand the issue to someone: an agent (routed, reserved for it) or a person (accountable)."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    issue_next.hand_to(db, issue, repository, current_user, data.username)
    return issue_next.next_view(db, issue, repository, current_user)


@router.post("/{number}/next/nudge")
async def nudge_agent(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user)):
    """Ask the holding agent for a status update."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    issue_next.nudge(db, repository, issue, current_user)
    return issue_next.next_view(db, issue, repository, current_user)


@router.post("/{number}/next/send-back")
async def send_back(owner: str, repo: str, number: int, data: SendBackIn, db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user)):
    """Return a hand-off to the agent with what needs to change."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    out = issue_next.send_back(db, repository, issue, current_user, data.reason)
    from ..services import rounds
    await rounds.flush_events(db, repository, current_user)
    from .agent_journal import _status_event
    await _status_event(issue, "dev_done", "in_progress", current_user, repository)
    out.pop("old_status", None)
    return issue_next.next_view(db, issue, repository, current_user)


class SpecChangeIn(BaseModel):
    action: str = Field(..., description="start_round | keep_going")


@router.post("/{number}/rounds/spec-change")
async def spec_change(owner: str, repo: str, number: int, data: SpecChangeIn, db: Session = Depends(get_db),
                      current_user: User = Depends(get_current_user_or_api_key)):
    """A linked spec changed while a round is open: start the next round against the new version, or keep
    going on it (people only — an agent never decides). 409 when someone already handled it."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    out = issue_next.spec_change(db, repository, issue, current_user, data.action)
    from ..services import rounds
    await rounds.flush_events(db, repository, current_user)
    from .agent import _emit_status_changed
    await _emit_status_changed(issue, out["old_status"], issue.status, current_user, repository)
    return issue_next.next_view(db, issue, repository, current_user)


@router.post("/{number}/next/unblock")
async def unblock(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                  current_user: User = Depends(get_current_user)):
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    issue_next.unblock(db, issue, current_user)
    return issue_next.next_view(db, issue, repository, current_user)
