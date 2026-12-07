"""Checks on an issue (docs/agent-loop-plan.md, step 3).

POST /repos/{owner}/{repo}/issues/{n}/checks           record a check (record_check)
GET  /repos/{owner}/{repo}/issues/{n}/checks           the issue's checks, newest first (list_checks)
POST /repos/{owner}/{repo}/issues/{n}/rounds/continue  a person starts the next round after a check-in
"""
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user, get_current_user_or_api_key
from ..models.user import User
from ..services import checks, issue_next, rounds
from ..core.issue_lock import lock_issue

router = APIRouter()


def _issue(owner: str, repo: str, number: int, db: Session, user: User):
    from .issues import _get_issue_or_404
    return _get_issue_or_404(owner, repo, number, db, user)


class CheckIn(BaseModel):
    kind: str = Field(..., max_length=40, description="device_test, unit_tests, e2e, lint, ci, manual_qa, ac_verification …")
    status: str = Field(..., description="pass | fail | error | skipped")
    summary: Optional[str] = Field(None, max_length=4000)
    artifact_id: Optional[str] = Field(None, max_length=80, description="The build it ran against")
    commit: Optional[str] = Field(None, max_length=80, description="…or the commit")
    report_artifact_id: Optional[str] = Field(None, max_length=80)
    ac: Optional[str] = Field(None, max_length=80, description="The acceptance criterion it verifies (id or ref, e.g. AC-2)")
    run_id: Optional[str] = Field(None, max_length=80)


@router.post("/{number}/checks", status_code=201)
async def record_check(owner: str, repo: str, number: int, data: CheckIn, db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_user_or_api_key)):
    """Record a check. A pass verifying an AC marks it met; a fail marks it not met — and in an open round
    sends the work round again (or, past the workspace's round limit, asks the accountable person)."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    old = issue.status
    c, outcome = checks.record(db, issue, repository, current_user, kind=data.kind, status=data.status,
                               summary=data.summary, artifact_id=data.artifact_id, commit=data.commit,
                               report_artifact_id=data.report_artifact_id, ac=data.ac, run_id=data.run_id)
    db.commit()
    await rounds.flush_events(db, repository, current_user)
    if issue.status != old:
        from .agent import _emit_status_changed
        await _emit_status_changed(issue, old, issue.status, current_user, repository)
    db.refresh(c)
    return {"check": checks.check_dict(db, c), **outcome}


@router.get("/{number}/checks")
async def list_checks(owner: str, repo: str, number: int, round: Optional[int] = Query(None),
                      db: Session = Depends(get_db), current_user: User = Depends(get_current_user_or_api_key)):
    _repository, issue = _issue(owner, repo, number, db, current_user)
    return {"issue_number": issue.number, "checks": checks.list_for(db, issue, round)}


@router.post("/{number}/rounds/continue")
async def continue_round(owner: str, repo: str, number: int, db: Session = Depends(get_db),
                         current_user: User = Depends(get_current_user)):
    """After a check-in: start the next round with the failure as its goal (people only)."""
    repository, issue = _issue(owner, repo, number, db, current_user)
    issue = await lock_issue(db, issue)   # one change at a time on this issue
    old = issue.status
    rounds.continue_round(db, issue, repository, current_user)
    from ..services.issue_status import set_status
    set_status(db, issue, "in_progress", actor=current_user, note="Next round started after a check-in")
    db.commit()
    await rounds.flush_events(db, repository, current_user)
    if old != issue.status:
        from .agent import _emit_status_changed
        await _emit_status_changed(issue, old, issue.status, current_user, repository)
    return issue_next.next_view(db, issue, repository, current_user)
