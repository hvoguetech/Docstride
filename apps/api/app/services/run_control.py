"""Run control-plane (7i5.6) — operator actions on agent runs.

Runs are observe-only by default (telemetry only flows in). These give an operator
soft, server-side control:

- ``cancel_run``  — abort the run and free its bead's claim-lock (stop attributing the
  work, release the bead).
- ``requeue_run`` — reopen/unblock the run's issue and free its lock so it re-enters the
  ready-queue for a fresh attempt (retry / re-dispatch).

SOFT CONTROL ONLY. There is no server->agent signal channel today, so cancel does NOT
kill a remote agent process — it manages server-side run/issue/lock state. A real mid-run
halt needs the control channel tracked separately (bead 1y4). Both functions run in the
caller's transaction (the endpoint commits) and never raise on the best-effort audit log.
"""

import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun
from ..models.issue import Issue, IssueState
from . import run_lifecycle
from .activity_log import record_event

logger = logging.getLogger(__name__)


def _run_issue(db: Session, run: AgentRun) -> Optional[Issue]:
    """The run's primary bound issue (denormalized run.issue_id), or None."""
    if run.issue_id is None:
        return None
    return db.query(Issue).filter(Issue.id == run.issue_id).first()


def _release_lock(issue: Issue) -> None:
    """Clear an issue's agent claim-lock (mirrors fleet.force_release_lock)."""
    issue.is_locked = False
    issue.locked_by_id = None
    issue.locked_at = None
    issue.lock_reason = None


def _audit(db: Session, event_type: str, issue: Issue, actor: str, comment: str) -> None:
    try:
        record_event(db, event_type, issue=issue,
                     bead_ref=getattr(issue, "external_ref", None),
                     actor=actor, comment=comment)
    except Exception as e:  # pragma: no cover - audit log is non-critical
        logger.debug("run_control %s event skipped: %s", event_type, e)


def cancel_run(db: Session, run: AgentRun, *, actor: str, reason: Optional[str] = None) -> Optional[Issue]:
    """Abort a run and free its bead's claim-lock. Returns the freed issue (or None when
    the run has no bound issue). Soft cancel: does not kill the agent process."""
    summary = f"cancelled by {actor}" + (f": {reason}" if reason else "")
    run_lifecycle.close_run(db, run, status="aborted", outcome=summary)
    issue = _run_issue(db, run)
    if issue is not None:
        _release_lock(issue)
        # Back to claimable; state stays OPEN. Leave an explicitly 'blocked' issue blocked.
        if issue.status == "in_progress":
            from .issue_status import set_status
            set_status(db, issue, "open", note=f"Run {summary}"[:200], record=False)
        _audit(db, "run_cancelled", issue, actor, summary)
    return issue


def requeue_run(db: Session, run: AgentRun, *, actor: str) -> Optional[Issue]:
    """Reopen/unblock the run's issue and free its lock so it re-enters the ready-queue
    for a fresh attempt (retry / re-dispatch). Returns the requeued issue (or None when the
    run has no bound issue). Does not auto-spawn a run — the next agent claims it."""
    issue = _run_issue(db, run)
    if issue is None:
        return None
    issue.state = IssueState.OPEN
    from .issue_status import set_status
    set_status(db, issue, "open", note=f"Requeued by {actor}"[:200], record=False)
    issue.closed_at = None
    _release_lock(issue)
    _audit(db, "run_requeued", issue, actor, f"requeued by {actor}")
    return issue
