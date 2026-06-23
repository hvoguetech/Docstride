"""Rework diagnostics API (nhi.15.1) — answers "why does an agent keep working
the same issue?".

This is the *detection* half of the Postgres/Dolt boundary (see
docs/rework-diagnostics-plan.md): it answers *what the agent did each time* —
runs-per-bead, per-attempt errors, blocker bounces — primarily from Postgres
telemetry. The spec-churn half (*how the spec changed between attempts*, via
dolt_diff over per-attempt snapshot hashes) is the explicit Dolt boundary piece
(get_spec_churn, below).

Signals assembled from already-captured data:
  - attempt_count    : # distinct AgentRuns bound to the issue via run_beads. [Postgres]
  - distinct_agents  : # distinct agents that worked the issue. [Postgres]
  - last_outcome     : the latest run's outcome (falls back to status). [Postgres]
  - blocker_count    : # report_blocker bounces — DocumentReview rows with
                       status=CHANGES_REQUESTED tied to the issue. [Postgres]
  - reopen_count     : best-effort count of bead activity events flipping
                       status closed -> open. NOT Postgres: this is sourced from
                       the DOLT activity log (beads_service.get_activity_log), so the
                       detection endpoint is not strictly pure-Postgres. It degrades
                       to 0 on any failure (no bead / Dolt unavailable), so it is a
                       non-fatal soft signal. [Dolt — soft]
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..core.access import ensure_repo_access
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.repository import Repository
from ..models.issue import Issue
from ..models.document import Document, DocumentReview, ReviewStatus
from ..models.reference import issue_document_table
from ..models.agent_trace import AgentRun, AgentTraceEvent, RunBead

logger = logging.getLogger(__name__)

router = APIRouter()


def get_repository_or_404(owner: str, repo: str, db: Session, current_user: User) -> Repository:
    """Get repository and check permissions."""
    repository = db.query(Repository)\
        .join(User, Repository.owner_id == User.id)\
        .filter(User.username == owner, Repository.name == repo)\
        .first()

    if not repository:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found"
        )

    ensure_repo_access(repository, current_user, db)

    return repository


def _linked_doc_ids(db: Session, issue: Issue) -> list:
    """Document ids linked to the issue via issue_documents (resolves spec docs)."""
    rows = db.query(issue_document_table.c.document_id).filter(
        issue_document_table.c.issue_id == issue.id
    ).all()
    return [r[0] for r in rows]


def _blocker_reviews(db: Session, issue: Issue, doc_ids: list) -> list:
    """report_blocker bounces for this issue: DocumentReview rows with
    CHANGES_REQUESTED. report_blocker (agent.py) stamps BOTH issue_id and document_id
    on the review, so we match on issue_id OR the issue's currently-linked spec docs —
    the issue_id arm still finds a blocker review whose spec doc was later unlinked,
    and the doc arm covers older rows written before issue_id was populated."""
    from sqlalchemy import or_

    clauses = [DocumentReview.issue_id == issue.id]
    if doc_ids:
        clauses.append(DocumentReview.document_id.in_(doc_ids))

    return db.query(DocumentReview).filter(
        or_(*clauses),
        DocumentReview.status == ReviewStatus.CHANGES_REQUESTED,
    ).order_by(DocumentReview.created_at.desc()).all()


def _reopen_count(db: Session, issue: Issue) -> int:
    """Best-effort reopen count: issue_events flipping status closed -> open. Any failure
    yields 0 — this is a soft signal."""
    try:
        from ..services import activity_log

        reopens = 0
        for ev in activity_log.get_activity(db, issue_id=issue.id, limit=200):
            new_v = (ev.get("new_value") or "").lower()
            old_v = (ev.get("old_value") or "").lower()
            if new_v == "open" and old_v == "closed":
                reopens += 1
        return reopens
    except Exception:  # pragma: no cover — soft signal
        logger.debug("reopen_count unavailable for issue %s", issue.id, exc_info=True)
        return 0


@router.get("")
async def list_rework_hotspots(
    owner: str,
    repo: str,
    min_attempts: int = Query(2, ge=1, description="Min distinct runs to count as rework"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List rework hotspots — issues worked by >=min_attempts agent runs.

    For each qualifying issue: attempt_count (distinct runs via run_beads),
    distinct_agents, last_outcome, blocker_count (report_blocker bounces),
    reopen_count (best-effort), and is_hotspot. Sorted by attempt_count desc.
    """
    repository = get_repository_or_404(owner, repo, db, current_user)

    # Attempt counts per issue: distinct runs bound via run_beads, scoped to repo.
    attempt_rows = (
        db.query(
            RunBead.issue_id.label("issue_id"),
            func.count(func.distinct(RunBead.run_id)).label("attempt_count"),
        )
        .join(Issue, RunBead.issue_id == Issue.id)
        .filter(Issue.repository_id == repository.id)
        .group_by(RunBead.issue_id)
        .having(func.count(func.distinct(RunBead.run_id)) >= min_attempts)
        .all()
    )

    hotspots = []
    for row in attempt_rows:
        issue = db.query(Issue).filter(Issue.id == row.issue_id).first()
        if not issue:
            continue

        # Distinct agents across the runs bound to this issue.
        distinct_agents = (
            db.query(func.count(func.distinct(AgentRun.agent_name)))
            .join(RunBead, RunBead.run_id == AgentRun.id)
            .filter(RunBead.issue_id == issue.id)
            .scalar()
        ) or 0

        # Latest run's outcome (fall back to status when no free-form outcome set).
        latest_run = (
            db.query(AgentRun)
            .join(RunBead, RunBead.run_id == AgentRun.id)
            .filter(RunBead.issue_id == issue.id)
            .order_by(AgentRun.started_at.desc())
            .first()
        )
        last_outcome = None
        if latest_run is not None:
            last_outcome = latest_run.outcome or latest_run.status

        doc_ids = _linked_doc_ids(db, issue)
        blocker_count = len(_blocker_reviews(db, issue, doc_ids))
        reopen_count = _reopen_count(db, issue)

        hotspots.append({
            "issue_number": issue.number,
            "title": issue.title,
            "attempt_count": int(row.attempt_count),
            "distinct_agents": int(distinct_agents),
            "last_outcome": last_outcome,
            "blocker_count": blocker_count,
            "reopen_count": reopen_count,
            "is_hotspot": True,
        })

    hotspots.sort(key=lambda h: h["attempt_count"], reverse=True)

    return {"hotspots": hotspots, "total": len(hotspots)}


@router.get("/{issue_number}")
async def get_issue_rework_detail(
    owner: str,
    repo: str,
    issue_number: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Per-issue attempt history — the operator's "why is this thrashing?" view.

    Returns the issue's attempts (runs joined via run_beads, ordered by start),
    each with status/outcome, event_count, and error_count; the report_blocker
    bounce trail; and the rollup counts (attempt/blocker/reopen).
    """
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    # Attempts: distinct runs bound to the issue, oldest first.
    runs = (
        db.query(AgentRun)
        .join(RunBead, RunBead.run_id == AgentRun.id)
        .filter(RunBead.issue_id == issue.id)
        .order_by(AgentRun.started_at)
        .all()
    )

    attempts = []
    for run in runs:
        event_count = (
            db.query(func.count(AgentTraceEvent.id))
            .filter(AgentTraceEvent.run_id == run.id)
            .scalar()
        ) or 0
        error_count = (
            db.query(func.count(AgentTraceEvent.id))
            .filter(
                AgentTraceEvent.run_id == run.id,
                AgentTraceEvent.is_error == True,  # noqa: E712
            )
            .scalar()
        ) or 0
        attempts.append({
            "run_id": str(run.id),
            "agent_name": run.agent_name,
            "status": run.status,
            "outcome": run.outcome,
            "started_at": str(run.started_at) if run.started_at else None,
            "ended_at": str(run.ended_at) if run.ended_at else None,
            "event_count": int(event_count),
            "error_count": int(error_count),
        })

    doc_ids = _linked_doc_ids(db, issue)
    blockers = _blocker_reviews(db, issue, doc_ids)
    blocker_trail = [{
        "reason": r.body,
        "created_at": str(r.created_at) if r.created_at else None,
    } for r in blockers]

    return {
        "issue_number": issue.number,
        "title": issue.title,
        "attempts": attempts,
        "blocker_trail": blocker_trail,
        "attempt_count": len(attempts),
        "blocker_count": len(blockers),
        "reopen_count": _reopen_count(db, issue),
    }


# Payload keys we use to normalize a tool call's "signature", per tool. The point is
# to identify *the same action repeated* across attempts, not byte-identical payloads.
# We keep this deliberately simple: one or a few salient input fields per known tool
# (the Bash command, the file a write/edit/read targeted, the command a Task ran), and
# fall back to a stable sorted dump of the whole payload for anything else. Tweak this
# map as new tools matter — it is the only place the "same action" rule lives.
_TOOL_SIGNATURE_KEYS = {
    "Bash": ("command",),
    "Edit": ("file_path",),
    "Write": ("file_path",),
    "Read": ("file_path",),
    "NotebookEdit": ("notebook_path",),
    "Glob": ("pattern",),
    "Grep": ("pattern",),
    "Task": ("subagent_type", "description"),
}

# Payload keys that are bookkeeping, not part of the action itself, and so must never
# contribute to a signature (e.g. the transcript-source marker stamped in runs.py).
_SIGNATURE_IGNORE_KEYS = ("_source",)


def _action_signature(event: AgentTraceEvent) -> Optional[str]:
    """Normalized signature for a tool-call event, or None for non-actions.

    Two events with the same signature represent "the agent doing the same thing
    again". The signature is ``tool_name`` plus a stable serialization of the
    salient input fields: for known tools (Bash/Edit/Read/...) just the field(s)
    in ``_TOOL_SIGNATURE_KEYS``; otherwise a sorted dump of the whole payload
    (minus bookkeeping keys). Only ``tool_use`` events carry an action; messages,
    thinking, tool_results, etc. return None and are ignored by the diff.
    """
    if event.type != "tool_use" or not event.tool_name:
        return None

    payload = event.payload if isinstance(event.payload, dict) else {}
    keys = _TOOL_SIGNATURE_KEYS.get(event.tool_name)
    if keys:
        parts = [f"{k}={payload.get(k)!r}" for k in keys]
    else:
        parts = [
            f"{k}={payload[k]!r}"
            for k in sorted(payload)
            if k not in _SIGNATURE_IGNORE_KEYS
        ]
    return f"{event.tool_name}({', '.join(parts)})"


def _action_index(events: list) -> dict:
    """Map signature -> list of {seq, is_error} for the run's tool-call events.

    Multiple identical calls within one run collapse under the same signature key;
    we keep each occurrence's seq/is_error so the diff can report counts and decide
    whether an action failed (any occurrence is_error counts as a failure here).
    """
    index: dict = {}
    for ev in events:
        sig = _action_signature(ev)
        if sig is None:
            continue
        index.setdefault(sig, []).append({
            "tool_name": ev.tool_name,
            "seq": ev.seq,
            "is_error": bool(ev.is_error),
        })
    return index


@router.get("/{issue_number}/attempt-diff")
async def get_attempt_diff(
    owner: str,
    repo: str,
    issue_number: int,
    run_a: str = Query(..., description="First attempt's run id"),
    run_b: str = Query(..., description="Second attempt's run id"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Attempt diff (nhi.15.2) — PURE POSTGRES. Compare two attempts' event
    timelines to answer *is the agent stuck doing the same thing?*

    Loads both runs' AgentTraceEvent timelines (ordered by seq) and compares their
    tool-call *signatures* (see ``_action_signature``):

      - ``repeated_actions``: signatures present in BOTH runs — the agent doing the
        same thing again. Those that errored in both runs are flagged
        ``repeated_failure`` (the "stuck in a loop" smoking gun).
      - ``divergent``: signatures present in only one of the two runs.

    This is the focused, telemetry-only attempt diff; full run-diff/replay is the
    separate nhi.10, and *how the spec changed between attempts* is the Dolt-half
    spec-churn endpoint above.
    """
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    # Resolve both runs, confirming each is actually bound to this issue (run_beads),
    # so callers can't diff timelines from runs that never touched this bead.
    def _load_run(run_id: str) -> Optional[AgentRun]:
        return (
            db.query(AgentRun)
            .join(RunBead, RunBead.run_id == AgentRun.id)
            .filter(AgentRun.id == run_id, RunBead.issue_id == issue.id)
            .first()
        )

    try:
        ar = _load_run(run_a)
        br = _load_run(run_b)
    except Exception:
        # Malformed UUIDs etc. — treat as "not found" rather than a 500.
        ar = br = None

    if ar is None or br is None:
        raise HTTPException(status_code=404, detail="One or both runs not found for this issue")

    def _events(run: AgentRun) -> list:
        return (
            db.query(AgentTraceEvent)
            .filter(AgentTraceEvent.run_id == run.id)
            .order_by(AgentTraceEvent.seq)
            .all()
        )

    a_events = _events(ar)
    b_events = _events(br)
    a_index = _action_index(a_events)
    b_index = _action_index(b_events)

    repeated_actions = []
    for sig in sorted(set(a_index) & set(b_index)):
        a_occ = a_index[sig]
        b_occ = b_index[sig]
        # "Repeated failure": the same action errored in BOTH runs — the agent is
        # stuck re-running something that keeps failing.
        repeated_failure = (
            any(o["is_error"] for o in a_occ) and any(o["is_error"] for o in b_occ)
        )
        repeated_actions.append({
            "signature": sig,
            "tool_name": a_occ[0]["tool_name"],
            "run_a_count": len(a_occ),
            "run_b_count": len(b_occ),
            "repeated_failure": repeated_failure,
        })

    divergent = []
    for sig in sorted(set(a_index) - set(b_index)):
        occ = a_index[sig]
        divergent.append({
            "signature": sig,
            "tool_name": occ[0]["tool_name"],
            "present_in": "run_a",
            "count": len(occ),
        })
    for sig in sorted(set(b_index) - set(a_index)):
        occ = b_index[sig]
        divergent.append({
            "signature": sig,
            "tool_name": occ[0]["tool_name"],
            "present_in": "run_b",
            "count": len(occ),
        })

    repeated_failures = sum(1 for a in repeated_actions if a["repeated_failure"])

    return {
        "run_a": str(ar.id),
        "run_b": str(br.id),
        "repeated_actions": repeated_actions,
        "divergent": divergent,
        "summary": {
            "run_a_events": len(a_events),
            "run_b_events": len(b_events),
            "repeated": len(repeated_actions),
            "repeated_failures": repeated_failures,
            "divergent": len(divergent),
        },
    }


@router.get("/{issue_number}/spec-churn")
async def get_spec_churn(
    owner: str,
    repo: str,
    issue_number: int,
    from_run: str = Query(..., description="Earlier attempt's run id"),
    to_run: str = Query(..., description="Later attempt's run id"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Spec-churn diff between two attempts (nhi.15.3), Postgres-backed (P4).

    Postgres telemetry answers *what the agent did each time*; this answers *how the spec
    changed between attempts* by diffing the two runs' captured spec revisions
    (``AgentRun.spec_revision_id``, recorded at claim time) — a unified diff of the two
    ``DocumentRevision.content_text`` values. Returns ``available:false`` (with a reason)
    when either run captured no spec revision (no linked spec at claim) or a revision row
    is missing — a soft signal. No Dolt.
    """
    repository = get_repository_or_404(owner, repo, db, current_user)

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    # Resolve both runs and confirm each is actually bound to this issue (run_beads),
    # so callers can't diff snapshots from runs that never touched this bead.
    def _load_run(run_id: str) -> Optional[AgentRun]:
        return (
            db.query(AgentRun)
            .join(RunBead, RunBead.run_id == AgentRun.id)
            .filter(AgentRun.id == run_id, RunBead.issue_id == issue.id)
            .first()
        )

    try:
        run_from = _load_run(from_run)
        run_to = _load_run(to_run)
    except Exception:
        # Malformed UUIDs etc. — treat as "not found" rather than a 500.
        run_from = run_to = None

    if run_from is None or run_to is None:
        return {"available": False, "reason": "One or both runs not found for this issue"}

    # P4: churn is computed from the spec revision each run captured at claim time
    # (AgentRun.spec_revision_id, set by run_lifecycle.bind_bead) — diff the two
    # DocumentRevisions' content_text. No Dolt.
    from_rev_id = run_from.spec_revision_id
    to_rev_id = run_to.spec_revision_id
    if not from_rev_id or not to_rev_id:
        return {
            "available": False,
            "reason": "A compared run has no captured spec revision (no linked spec when it claimed)",
        }

    if from_rev_id == to_rev_id:
        return {
            "available": True,
            "from_revision": str(from_rev_id),
            "to_revision": str(to_rev_id),
            "changes": [],
        }

    from ..models.document import DocumentRevision

    from_rev = db.get(DocumentRevision, from_rev_id)
    to_rev = db.get(DocumentRevision, to_rev_id)
    if from_rev is None or to_rev is None:
        return {"available": False, "reason": "A captured spec revision row is missing"}

    from_text = from_rev.content_text or ""
    to_text = to_rev.content_text or ""
    if from_text == to_text:
        # Distinct revision rows, identical content (e.g. a title-only bump).
        return {
            "available": True,
            "from_revision": str(from_rev_id),
            "to_revision": str(to_rev_id),
            "changes": [],
        }

    import difflib

    diff_lines = list(difflib.unified_diff(
        from_text.splitlines(),
        to_text.splitlines(),
        fromfile=f"revision {from_rev_id}",
        tofile=f"revision {to_rev_id}",
        lineterm="",
    ))
    MAX_DIFF_LINES = 300
    truncated = len(diff_lines) > MAX_DIFF_LINES
    return {
        "available": True,
        "from_revision": str(from_rev_id),
        "to_revision": str(to_rev_id),
        "changes": [{
            "field": "content_text",
            "diff": "\n".join(diff_lines[:MAX_DIFF_LINES]),
            "truncated": truncated,
        }],
    }
