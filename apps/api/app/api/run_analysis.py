"""Deep-debugging run analysis API (nhi.10).

This is the *deep debugging* half of the Agent Trace & Inspector epic. It is a
SECOND router mounted on the same ``{API_V1_STR}/runs`` prefix as ``runs.py`` —
kept separate so the run-lifecycle endpoints stay churn-free. All endpoints are
authed via ``get_current_user_or_api_key``.

Endpoints:
  - GET /diff?run_a=&run_b= — full side-by-side step alignment of two runs'
    event timelines (generalizes the focused signature logic in
    ``rework.get_attempt_diff``: that returns set-style repeated/divergent tallies
    for two attempts of ONE issue; this returns an ordered, positional
    ``steps[]`` diff of ANY two runs, with each step tagged same/changed/only_a/
    only_b).
  - GET /{run_id}/outcome — the run's outcome links: its issue's LinkedPullRequest
    rows, the bead's close_reason/status (best-effort via Dolt), and run.outcome.
  - POST/GET /{run_id}/events/{event_id}/annotations — human 'why' notes on a step.

Replay (stepping over the timeline) needs no backend: the client paginates the
existing ``/runs/{id}/events`` endpoint.
"""

import logging
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..rbac.enforcer import get_user_roles
from ..models.user import User
from ..models.repository import Repository
from ..models.workspace import Workspace
from ..models.issue import Issue
from ..models.linked_pr import LinkedPullRequest
from ..models.agent_trace import (
    AgentRun,
    AgentTraceEvent,
    AgentEventAnnotation,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def _accessible_repo_ids(db: Session, user: User) -> set:
    """Repository ids the caller may see — repos they own + repos in workspaces they're a
    member of. Mirrors core.access.ensure_repo_access / fleet._accessible_repo_ids;
    replicated locally to keep this router free of churny sibling imports."""
    ids = {
        rid for (rid,) in db.query(Repository.id).filter(Repository.owner_id == user.id).all()
    }
    for ws in db.query(Workspace).all():
        try:
            if get_user_roles(user.username, ws.slug):
                ids.update(
                    rid for (rid,) in
                    db.query(Repository.id).filter(Repository.workspace_id == ws.id).all()
                )
        except Exception:  # pragma: no cover - RBAC lookup is best-effort
            pass
    return ids


@router.get("/tool-analytics")
async def tool_analytics(
    days: int = Query(7, ge=1, le=90, description="Look-back window in days"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Aggregate tool-call activity across the caller's runs (atlas #224).

    Per-tool call counts, error rate, avg duration and token totals over completed tool
    calls (``tool_result`` events) within the look-back window, scoped to repos the caller
    can access. Powers the tool-analytics dashboard."""
    repo_ids = _accessible_repo_ids(db, current_user)
    empty = {"total_calls": 0, "total_errors": 0, "error_rate": 0.0,
             "distinct_tools": 0, "total_tokens": 0}
    if not repo_ids:
        return {"window_days": days, "summary": empty, "tools": []}

    since = func.now() - timedelta(days=days)
    err = case((AgentTraceEvent.is_error == True, 1), else_=0)  # noqa: E712
    rows = (
        db.query(
            AgentTraceEvent.tool_name.label("tool_name"),
            func.count().label("calls"),
            func.sum(err).label("errors"),
            func.avg(AgentTraceEvent.duration_ms).label("avg_ms"),
            func.coalesce(func.sum(AgentTraceEvent.tokens), 0).label("tokens"),
        )
        .join(AgentRun, AgentTraceEvent.run_id == AgentRun.id)
        .filter(
            AgentRun.repository_id.in_(repo_ids),
            AgentTraceEvent.type == "tool_result",
            AgentTraceEvent.tool_name.isnot(None),
            AgentTraceEvent.started_at >= since,
        )
        .group_by(AgentTraceEvent.tool_name)
        .order_by(func.count().desc())
        .all()
    )

    tools = []
    total_calls = total_errors = total_tokens = 0
    for r in rows:
        calls = int(r.calls or 0)
        errors = int(r.errors or 0)
        toks = int(r.tokens or 0)
        total_calls += calls
        total_errors += errors
        total_tokens += toks
        tools.append({
            "tool_name": r.tool_name,
            "calls": calls,
            "errors": errors,
            "error_rate": round(errors / calls, 3) if calls else 0.0,
            "avg_duration_ms": int(r.avg_ms) if r.avg_ms is not None else None,
            "tokens": toks,
        })

    return {
        "window_days": days,
        "summary": {
            "total_calls": total_calls,
            "total_errors": total_errors,
            "error_rate": round(total_errors / total_calls, 3) if total_calls else 0.0,
            "distinct_tools": len(tools),
            "total_tokens": total_tokens,
        },
        "tools": tools,
    }


# ── Shared serialization ─────────────────────────────────────────────────────
# Mirrors runs._event_dict but kept local so this router never imports from
# runs.py (avoids a circular-import / churn coupling). The diff/annotation views
# need the same event shape the inspector already consumes.
def _event_dict(e: AgentTraceEvent) -> dict:
    return {
        "id": str(e.id),
        "seq": e.seq,
        "parent_event_id": str(e.parent_event_id) if e.parent_event_id else None,
        "type": e.type,
        "role": e.role,
        "tool_name": e.tool_name,
        "payload": e.payload,
        "preview": e.preview,
        "has_blob": bool(e.blob_key),
        "is_error": e.is_error,
        "tokens": e.tokens,
        "duration_ms": e.duration_ms,
        "started_at": str(e.started_at) if e.started_at else None,
        "created_at": str(e.created_at) if e.created_at else None,
    }


# ── Step alignment for the run diff ──────────────────────────────────────────
# A step's "key" is what makes two events count as the same logical action when
# aligning timelines: (type, tool_name, normalized payload key). We pull a single
# salient payload field per known tool (the Bash command, the Edit/Write/Read
# file_path, a doc heading, ...) so re-running the same command in two runs lines
# up as one step. Anything without a known salient field keys on (type, tool_name)
# alone — enough to align "the Nth message" / "the Nth Glob" positionally.
_KEY_PAYLOAD_FIELD = {
    "Bash": "command",
    "Edit": "file_path",
    "MultiEdit": "file_path",
    "Write": "file_path",
    "Read": "file_path",
    "NotebookEdit": "notebook_path",
    "Glob": "pattern",
    "Grep": "pattern",
    "Task": "description",
}
# Payload keys that are bookkeeping, not part of the action (transcript-source
# marker stamped in runs.py) — never used to key/compare a step.
_IGNORE_PAYLOAD_KEYS = ("_source",)


def _payload_dict(event: AgentTraceEvent) -> dict:
    return event.payload if isinstance(event.payload, dict) else {}


def _normalized_payload_key(event: AgentTraceEvent) -> Optional[str]:
    """The salient payload value that identifies this event's action, or None.

    For known tools, the one field in ``_KEY_PAYLOAD_FIELD`` (Bash command, Edit
    file_path, ...). For a heading-bearing payload (doc spec sections), the
    ``heading``. Otherwise None — those events align on (type, tool_name) by
    position.
    """
    payload = _payload_dict(event)
    if event.tool_name and event.tool_name in _KEY_PAYLOAD_FIELD:
        val = payload.get(_KEY_PAYLOAD_FIELD[event.tool_name])
        return None if val is None else str(val)
    if "heading" in payload:
        return None if payload.get("heading") is None else str(payload["heading"])
    return None


def _step_key(event: AgentTraceEvent) -> tuple:
    """Alignment key: (type, tool_name, normalized payload key)."""
    return (event.type, event.tool_name, _normalized_payload_key(event))


def _comparable_payload(event: AgentTraceEvent) -> dict:
    """Payload minus bookkeeping keys, for the same-vs-changed decision."""
    return {k: v for k, v in _payload_dict(event).items() if k not in _IGNORE_PAYLOAD_KEYS}


def _files_touched(events: list) -> list:
    """Distinct file paths written/edited in a run (the surface it changed)."""
    seen: list = []
    for e in events:
        if e.tool_name in ("Edit", "MultiEdit", "Write"):
            fp = _payload_dict(e).get("file_path")
            if fp and fp not in seen:
                seen.append(fp)
    return seen


def _align_steps(a_events: list, b_events: list) -> list:
    """Order-preserving alignment of two event timelines into diff steps.

    A two-pointer merge over the seq-ordered timelines, matching on ``_step_key``.
    Each emitted step is one of:
      - ``same``    : both runs have this step, comparable payloads equal.
      - ``changed`` : both runs have the step (same key) but payloads differ.
      - ``only_a`` / ``only_b`` : the step exists in just one run.

    When keys differ at the cursor we look ahead in the *other* run for a near-term
    match (so a single inserted step in one run shows as ``only_*`` rather than
    desyncing everything after it); if none is near, we emit the lower-seq side as
    ``only_*`` and advance. This is intentionally a heuristic LCS-lite, not a true
    minimal edit script — it keeps timelines readable for side-by-side debugging.
    """
    # Precompute keys once.
    a_keys = [_step_key(e) for e in a_events]
    b_keys = [_step_key(e) for e in b_events]
    LOOKAHEAD = 8  # how far to scan for a re-sync match before giving up

    steps: list = []
    i = j = 0
    na, nb = len(a_events), len(b_events)
    while i < na and j < nb:
        if a_keys[i] == b_keys[j]:
            ae, be = a_events[i], b_events[j]
            status = "same" if _comparable_payload(ae) == _comparable_payload(be) else "changed"
            steps.append({"status": status, "a": _event_dict(ae), "b": _event_dict(be)})
            i += 1
            j += 1
            continue

        # Keys differ — does b's current step reappear soon in a (a inserted steps)?
        match_in_a = next(
            (k for k in range(i + 1, min(i + 1 + LOOKAHEAD, na)) if a_keys[k] == b_keys[j]),
            None,
        )
        # Or does a's current step reappear soon in b (b inserted steps)?
        match_in_b = next(
            (k for k in range(j + 1, min(j + 1 + LOOKAHEAD, nb)) if b_keys[k] == a_keys[i]),
            None,
        )

        if match_in_a is not None and (match_in_b is None or (match_in_a - i) <= (match_in_b - j)):
            # a has extra step(s) before the re-sync — emit a's current as only_a.
            steps.append({"status": "only_a", "a": _event_dict(a_events[i]), "b": None})
            i += 1
        elif match_in_b is not None:
            steps.append({"status": "only_b", "a": None, "b": _event_dict(b_events[j])})
            j += 1
        else:
            # No near re-sync either way — emit both sides as only_* and advance both,
            # treating them as a swap rather than letting the whole tail desync.
            steps.append({"status": "only_a", "a": _event_dict(a_events[i]), "b": None})
            steps.append({"status": "only_b", "a": None, "b": _event_dict(b_events[j])})
            i += 1
            j += 1

    while i < na:
        steps.append({"status": "only_a", "a": _event_dict(a_events[i]), "b": None})
        i += 1
    while j < nb:
        steps.append({"status": "only_b", "a": None, "b": _event_dict(b_events[j])})
        j += 1

    return steps


@router.get("/diff")
async def diff_runs(
    run_a: str = Query(..., description="First run id"),
    run_b: str = Query(..., description="Second run id"),
    limit: int = Query(2000, le=5000, description="Max events loaded per run"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Side-by-side diff of two runs' event timelines (nhi.10).

    Loads each run's seq-ordered events and aligns them into ``steps[]`` where each
    step is ``same`` / ``changed`` / ``only_a`` / ``only_b`` (see ``_align_steps``).
    ``summary`` rolls up the step counts plus the distinct files each run touched
    and each run's outcome. Use this to answer "what did the two attempts do
    differently?" across the whole timeline (the focused, set-style attempt diff is
    ``rework.get_attempt_diff``).
    """
    def _load_run(run_id: str) -> Optional[AgentRun]:
        try:
            return db.query(AgentRun).filter(AgentRun.id == run_id).first()
        except Exception:
            # Malformed UUID etc. — treat as not found rather than a 500.
            return None

    ar = _load_run(run_a)
    br = _load_run(run_b)
    if ar is None or br is None:
        raise HTTPException(status_code=404, detail="One or both runs not found")

    def _events(run: AgentRun) -> list:
        return (
            db.query(AgentTraceEvent)
            .filter(AgentTraceEvent.run_id == run.id)
            .order_by(AgentTraceEvent.seq)
            .limit(limit)
            .all()
        )

    a_events = _events(ar)
    b_events = _events(br)

    steps = _align_steps(a_events, b_events)

    counts = {"same": 0, "changed": 0, "only_a": 0, "only_b": 0}
    for s in steps:
        counts[s["status"]] += 1

    return {
        "run_a": str(ar.id),
        "run_b": str(br.id),
        "steps": steps,
        "summary": {
            "same": counts["same"],
            "changed": counts["changed"],
            "only_a": counts["only_a"],
            "only_b": counts["only_b"],
            "files_touched_a": _files_touched(a_events),
            "files_touched_b": _files_touched(b_events),
            "outcome_a": ar.outcome or ar.status,
            "outcome_b": br.outcome or br.status,
        },
    }


@router.get("/{run_id}/outcome")
async def get_run_outcome(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Outcome links for a run (nhi.10) — "what did this run produce?".

    Assembles three sources:
      - ``pull_requests``: LinkedPullRequest rows for the run's issue (state, url,
        number, ci_status, merged_at) — the code that shipped.
      - ``bead``: best-effort ``status`` / ``close_reason`` for the run's bead,
        looked up by ``run.bead_external_ref`` via the Dolt-backed beads service.
        Degrades to ``{available: false}`` if there's no ref or Dolt is unreachable.
      - ``outcome``: the run's own free-form outcome text and lifecycle status.
    """
    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    # Linked PRs for the run's issue (the run's denormalized issue_id is the
    # authoritative correlation; an issue may have several PRs over its life).
    pull_requests = []
    if run.issue_id:
        prs = (
            db.query(LinkedPullRequest)
            .filter(LinkedPullRequest.issue_id == run.issue_id)
            .order_by(LinkedPullRequest.created_at.desc())
            .all()
        )
        for pr in prs:
            pull_requests.append({
                "number": pr.github_pr_number,
                "url": pr.github_pr_url,
                "title": pr.title,
                "state": pr.state,
                "branch": pr.branch,
                "ci_status": pr.ci_status,
                "merged_at": str(pr.merged_at) if pr.merged_at else None,
            })

    # Bead close state — from the Postgres Issue the run worked + its 'closed' event
    # (close_reason lives in the issue_event payload.comment now). Best-effort; never fatal.
    bead_info = {"available": False, "reason": None}
    if run.issue_id:
        try:
            from ..models.issue import Issue as _Issue
            from ..services import activity_log

            issue = db.get(_Issue, run.issue_id)
            if issue is not None:
                close_reason = None
                for ev in activity_log.get_activity(db, issue_id=issue.id, limit=50):
                    if ev["event_type"] == "closed":
                        close_reason = ev.get("comment")
                        break
                bead_info = {
                    "available": True,
                    "bead_external_ref": issue.external_ref,
                    "status": issue.status,
                    "close_reason": close_reason,
                    "closed_at": issue.closed_at.isoformat() if issue.closed_at else None,
                }
            else:
                bead_info = {
                    "available": False,
                    "bead_external_ref": run.bead_external_ref,
                    "reason": "Issue not found for run",
                }
        except Exception:
            logger.debug(
                "outcome: issue lookup failed for run %s (issue %s)",
                run.id, run.issue_id, exc_info=True,
            )
            bead_info = {"available": False, "reason": "lookup failed"}

    return {
        "run_id": str(run.id),
        "status": run.status,
        "outcome": run.outcome,
        "issue_id": str(run.issue_id) if run.issue_id else None,
        "pull_requests": pull_requests,
        "bead": bead_info,
    }


# ── Annotations ──────────────────────────────────────────────────────────────
class AnnotationCreate(BaseModel):
    body: str


def _annotation_dict(a: AgentEventAnnotation) -> dict:
    author_name = None
    if a.author is not None:
        author_name = getattr(a.author, "username", None) or getattr(a.author, "name", None)
    return {
        "id": str(a.id),
        "event_id": str(a.event_id),
        "author_id": str(a.author_id) if a.author_id else None,
        "author_name": author_name,
        "body": a.body,
        "created_at": str(a.created_at) if a.created_at else None,
    }


def _load_event_for_run(db: Session, run_id: str, event_id: str) -> AgentTraceEvent:
    """Resolve an event that belongs to the given run, or 404."""
    try:
        event = (
            db.query(AgentTraceEvent)
            .filter(AgentTraceEvent.id == event_id, AgentTraceEvent.run_id == run_id)
            .first()
        )
    except Exception:
        # Malformed UUID — not found, not a 500.
        event = None
    if not event:
        raise HTTPException(status_code=404, detail="Event not found for this run")
    return event


@router.post("/{run_id}/events/{event_id}/annotations")
async def create_event_annotation(
    run_id: str,
    event_id: str,
    data: AnnotationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Pin a human 'why' note onto a trace event (nhi.10). Author is the caller."""
    body = (data.body or "").strip()
    if not body:
        raise HTTPException(status_code=400, detail="Annotation body is required")

    _load_event_for_run(db, run_id, event_id)

    annotation = AgentEventAnnotation(
        event_id=event_id,
        author_id=current_user.id,
        body=body,
    )
    db.add(annotation)
    db.commit()
    db.refresh(annotation)
    return _annotation_dict(annotation)


@router.get("/{run_id}/events/{event_id}/annotations")
async def list_event_annotations(
    run_id: str,
    event_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List the 'why' notes pinned to a trace event, oldest first."""
    _load_event_for_run(db, run_id, event_id)

    annotations = (
        db.query(AgentEventAnnotation)
        .filter(AgentEventAnnotation.event_id == event_id)
        .order_by(AgentEventAnnotation.created_at)
        .all()
    )
    return {
        "run_id": str(run_id),
        "event_id": str(event_id),
        "annotations": [_annotation_dict(a) for a in annotations],
        "total": len(annotations),
    }
