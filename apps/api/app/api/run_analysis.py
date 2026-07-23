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
import re
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..rbac.enforcer import get_user_roles
from ..services import run_lifecycle
from ..models.user import User
from ..models.repository import Repository
from ..models.workspace import Workspace
from ..models.issue import Issue
from ..models.linked_pr import LinkedPullRequest
from ..models.agent_trace import (
    AgentRun,
    AgentTraceEvent,
    AgentEventAnnotation,
    RunBead,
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


def _require_run_access(db: Session, run: AgentRun, current_user: User) -> None:
    """Tenant guard for by-id run reads (diff/outcome/churn/annotations). The caller may
    read a run only if it's their own OR attributable to a repo they can access (via
    repository_id, else its bound issue). 404 (not 403) so we never confirm a run's
    existence to an unauthorized caller. Local mirror of runs._require_run_access — kept
    here to avoid importing the churn-free runs.py router (matches _accessible_repo_ids)."""
    if run.agent_user_id is not None and run.agent_user_id == current_user.id:
        return
    accessible = _accessible_repo_ids(db, current_user)
    repo_id = run.repository_id
    if repo_id is None:
        issue_id = run.issue_id
        if issue_id is None:
            link = (
                db.query(RunBead)
                .filter(RunBead.run_id == run.id, RunBead.issue_id.isnot(None))
                .order_by(RunBead.claimed_at.desc())
                .first()
            )
            issue_id = link.issue_id if link else None
        if issue_id is not None:
            row = db.query(Issue.repository_id).filter(Issue.id == issue_id).first()
            repo_id = row[0] if row else None
    if repo_id is None or repo_id not in accessible:
        raise HTTPException(status_code=404, detail="Run not found")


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


@router.get("/analytics")
async def run_analytics(
    days: int = Query(30, ge=1, le=365, description="Look-back window in days"),
    repository_id: Optional[str] = Query(None),
    model: Optional[str] = Query(None),
    agent: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Run-level analytics across the caller's runs (atlas #236).

    SQL group-by aggregation over existing ``AgentRun`` columns (no per-run event scans,
    no schema change beyond ``turn_index``/``turn_count``), scoped to repos the caller can
    access over a look-back window: run outcome/status distribution, attempts-per-issue
    (rework), tokens/cost + cache-hit ratio overall and by model, turns-per-run, error
    activity, and mean run duration. Powers the run-analytics dashboard (#237)."""
    repo_ids = _accessible_repo_ids(db, current_user)
    empty = {
        "window_days": days,
        "summary": {
            "runs": 0, "issues": 0, "total_tokens": 0, "total_cost": 0.0,
            "avg_tokens": 0, "avg_turns": None, "cache_hit_ratio": 0.0,
            "error_runs": 0, "avg_duration_sec": None,
        },
        "by_status": [], "by_model": [], "attempts_per_issue": {
            "avg": 0.0, "histogram": {"1": 0, "2": 0, "3+": 0}, "top_rework": [],
        },
        "errors_by_tool": [],
    }
    if not repo_ids:
        return empty

    since = func.now() - timedelta(days=days)
    base = _run_filters(repo_ids, since=since, repository_id=repository_id,
                        model=model, agent=agent, status=status)

    # Token components coalesced per-row so a NULL split field doesn't null the sum.
    comp = (
        func.coalesce(AgentRun.input_tokens, 0)
        + func.coalesce(AgentRun.output_tokens, 0)
        + func.coalesce(AgentRun.cache_read_tokens, 0)
        + func.coalesce(AgentRun.cache_creation_tokens, 0)
    )
    cache_read = func.coalesce(AgentRun.cache_read_tokens, 0)

    def _ratio(read, total) -> float:
        return round(float(read) / float(total), 3) if total else 0.0

    # ── Summary ──
    agg = (
        db.query(
            func.count().label("runs"),
            func.count(func.distinct(AgentRun.issue_id)).label("issues"),
            func.coalesce(func.sum(AgentRun.total_tokens), 0).label("tokens"),
            func.coalesce(func.sum(AgentRun.total_cost), 0).label("cost"),
            func.avg(AgentRun.total_tokens).label("avg_tokens"),
            func.avg(AgentRun.turn_count).label("avg_turns"),
            func.coalesce(func.sum(cache_read), 0).label("cache_read"),
            func.coalesce(func.sum(comp), 0).label("all_tokens"),
            func.coalesce(
                func.sum(case((AgentRun.error_count > 0, 1), else_=0)), 0
            ).label("error_runs"),
            func.avg(
                func.extract("epoch", AgentRun.ended_at - AgentRun.started_at)
            ).label("avg_dur"),
        )
        .filter(*base)
        .one()
    )
    summary = {
        "runs": int(agg.runs or 0),
        "issues": int(agg.issues or 0),
        "total_tokens": int(agg.tokens or 0),
        "total_cost": round(float(agg.cost or 0), 4),
        "avg_tokens": int(agg.avg_tokens) if agg.avg_tokens is not None else 0,
        "avg_turns": round(float(agg.avg_turns), 1) if agg.avg_turns is not None else None,
        "cache_hit_ratio": _ratio(agg.cache_read, agg.all_tokens),
        "error_runs": int(agg.error_runs or 0),
        "avg_duration_sec": int(agg.avg_dur) if agg.avg_dur is not None else None,
    }

    # ── Outcome / status distribution ──
    by_status = [
        {"status": s, "count": int(n)}
        for s, n in (
            db.query(AgentRun.status, func.count())
            .filter(*base)
            .group_by(AgentRun.status)
            .order_by(func.count().desc())
            .all()
        )
    ]

    # ── By model (cost/tokens/cache/turns) ──
    by_model = []
    for row in (
        db.query(
            AgentRun.model.label("model"),
            func.count().label("runs"),
            func.coalesce(func.sum(AgentRun.total_tokens), 0).label("tokens"),
            func.coalesce(func.sum(AgentRun.total_cost), 0).label("cost"),
            func.avg(AgentRun.turn_count).label("avg_turns"),
            func.coalesce(func.sum(cache_read), 0).label("cache_read"),
            func.coalesce(func.sum(comp), 0).label("all_tokens"),
        )
        .filter(*base)
        .group_by(AgentRun.model)
        .order_by(func.count().desc())
        .all()
    ):
        by_model.append({
            "model": row.model or "(unknown)",
            "runs": int(row.runs),
            "total_tokens": int(row.tokens or 0),
            "total_cost": round(float(row.cost or 0), 4),
            "avg_turns": round(float(row.avg_turns), 1) if row.avg_turns is not None else None,
            "cache_hit_ratio": _ratio(row.cache_read, row.all_tokens),
        })

    # ── Attempts per issue (rework) ──
    attempt_rows = (
        db.query(AgentRun.issue_id, func.count().label("n"))
        .filter(*base, AgentRun.issue_id.isnot(None))
        .group_by(AgentRun.issue_id)
        .all()
    )
    attempts = [int(n) for _, n in attempt_rows]
    hist = {
        "1": sum(1 for n in attempts if n == 1),
        "2": sum(1 for n in attempts if n == 2),
        "3+": sum(1 for n in attempts if n >= 3),
    }
    top = sorted(((iid, int(n)) for iid, n in attempt_rows if int(n) >= 2),
                 key=lambda r: r[1], reverse=True)[:8]
    id_to_num = {}
    if top:
        id_to_num = {
            iid: num
            for iid, num in db.query(Issue.id, Issue.number)
            .filter(Issue.id.in_([iid for iid, _ in top]))
            .all()
        }
    attempts_per_issue = {
        "avg": round(sum(attempts) / len(attempts), 2) if attempts else 0.0,
        "histogram": hist,
        "top_rework": [
            {"issue_id": str(iid), "issue_number": id_to_num.get(iid), "attempts": n}
            for iid, n in top
        ],
    }

    # ── Error activity by tool (error_type is unpopulated by ingest; group by tool) ──
    errors_by_tool = [
        {"tool_name": t, "errors": int(n)}
        for t, n in (
            db.query(AgentTraceEvent.tool_name, func.count())
            .join(AgentRun, AgentTraceEvent.run_id == AgentRun.id)
            .filter(
                AgentRun.repository_id.in_(repo_ids),
                AgentRun.started_at >= since,
                AgentTraceEvent.is_error == True,  # noqa: E712
                AgentTraceEvent.tool_name.isnot(None),
            )
            .group_by(AgentTraceEvent.tool_name)
            .order_by(func.count().desc())
            .limit(12)
            .all()
        )
    ]

    return {
        "window_days": days,
        "summary": summary,
        "by_status": by_status,
        "by_model": by_model,
        "attempts_per_issue": attempts_per_issue,
        "errors_by_tool": errors_by_tool,
    }


# ── Aggregation for the analytics dashboard (atlas #262) ──────────────────────
# Server-side, tenant-scoped time-series + pivot over AgentRun. Buckets are computed in
# IST (Asia/Kolkata) so day/week boundaries align to India time (the resolved decision on
# the Telemetry Analytics spec), not UTC.

_IST = "Asia/Kolkata"
_INTERVALS = {"hour", "day", "week"}


def _token_comp():
    """Coalesced per-type token sum expression (input+output+cache_read+cache_creation)."""
    return (
        func.coalesce(AgentRun.input_tokens, 0)
        + func.coalesce(AgentRun.output_tokens, 0)
        + func.coalesce(AgentRun.cache_read_tokens, 0)
        + func.coalesce(AgentRun.cache_creation_tokens, 0)
    )


def _run_metric(metric: str):
    """(aggregate expression, post-process fn) for an allowlisted run-level metric, or None."""
    dur = func.extract("epoch", AgentRun.ended_at - AgentRun.started_at)
    cache_ratio = func.coalesce(
        func.sum(func.coalesce(AgentRun.cache_read_tokens, 0)) * 1.0
        / func.nullif(func.sum(_token_comp()), 0),
        0,
    )
    metrics = {
        "runs": (func.count(), lambda v: int(v or 0)),
        "cost": (func.coalesce(func.sum(AgentRun.total_cost), 0), lambda v: round(float(v or 0), 4)),
        "tokens": (func.coalesce(func.sum(AgentRun.total_tokens), 0), lambda v: int(v or 0)),
        "avg_turns": (func.avg(AgentRun.turn_count),
                      lambda v: round(float(v), 2) if v is not None else None),
        "avg_duration": (func.avg(dur), lambda v: int(v) if v is not None else None),
        "error_rate": (func.avg(case((AgentRun.error_count > 0, 1.0), else_=0.0)),
                       lambda v: round(float(v), 3) if v is not None else 0.0),
        "churn_rate": (func.avg(case((AgentRun.error_count >= 3, 1.0), else_=0.0)),
                       lambda v: round(float(v), 3) if v is not None else 0.0),
        "cache_hit_ratio": (cache_ratio, lambda v: round(float(v or 0), 3)),
    }
    return metrics.get(metric)


_RUN_DIMS = {
    "repository": AgentRun.repository_id,
    "workspace": AgentRun.workspace_id,
    "model": AgentRun.model,
    "agent": AgentRun.agent_name,
    "status": AgentRun.status,
    "session_source": AgentRun.session_source,
}


def _run_filters(repo_ids, *, since, repository_id=None, model=None, agent=None, status=None):
    """Common tenant + window + optional-slice filters for run-level aggregations."""
    f = [AgentRun.repository_id.in_(repo_ids), AgentRun.started_at >= since]
    if repository_id:
        f.append(AgentRun.repository_id == repository_id)
    if model:
        f.append(AgentRun.model == model)
    if agent:
        f.append(AgentRun.agent_name == agent)
    if status:
        f.append(AgentRun.status == status)
    return f


def _stringify(v) -> Optional[str]:
    return str(v) if v is not None else None


def _label_dims(db: Session, dimension: str, rows: list) -> None:
    """Enrich repository/workspace pivot rows with human labels (owner/name, workspace name)."""
    if dimension == "repository":
        ids = [r["key"] for r in rows if r["key"]]
        if not ids:
            return
        m = {
            str(rid): f"{owner}/{name}"
            for rid, name, owner in (
                db.query(Repository.id, Repository.name, User.username)
                .join(User, Repository.owner_id == User.id)
                .filter(Repository.id.in_(ids))
                .all()
            )
        }
        for r in rows:
            r["label"] = m.get(r["key"], r["key"] or "(none)")
    elif dimension == "workspace":
        ids = [r["key"] for r in rows if r["key"]]
        if not ids:
            return
        m = {
            str(wid): (name or slug)
            for wid, name, slug in (
                db.query(Workspace.id, Workspace.name, Workspace.slug)
                .filter(Workspace.id.in_(ids)).all()
            )
        }
        for r in rows:
            r["label"] = m.get(r["key"], r["key"] or "(none)")
    else:
        for r in rows:
            if not r.get("label"):
                r["label"] = r["key"] or "(none)"


@router.get("/timeseries")
async def run_timeseries(
    metric: str = Query("runs"),
    interval: str = Query("day"),
    days: int = Query(30, ge=1, le=365),
    repository_id: Optional[str] = Query(None),
    model: Optional[str] = Query(None),
    agent: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Time-bucketed run metric over a look-back window, bucketed in IST (atlas #262).

    ``metric`` in {runs, cost, tokens, avg_turns, avg_duration, error_rate, churn_rate,
    cache_hit_ratio}; ``interval`` in {hour, day, week}. Powers the dashboard trend charts."""
    if interval not in _INTERVALS:
        raise HTTPException(status_code=422, detail=f"interval must be one of {sorted(_INTERVALS)}")
    m = _run_metric(metric)
    if m is None:
        raise HTTPException(status_code=422, detail="unknown metric")
    repo_ids = _accessible_repo_ids(db, current_user)
    if not repo_ids:
        return {"metric": metric, "interval": interval, "window_days": days,
                "timezone": _IST, "series": []}
    since = func.now() - timedelta(days=days)
    filters = _run_filters(repo_ids, since=since, repository_id=repository_id,
                           model=model, agent=agent, status=status)
    bucket = func.date_trunc(interval, func.timezone(_IST, AgentRun.started_at))
    expr, post = m
    rows = (
        db.query(bucket.label("bucket"), expr.label("v"))
        .filter(*filters)
        .group_by(bucket)
        .order_by(bucket)
        .all()
    )
    series = [
        {"bucket": r.bucket.isoformat() if r.bucket is not None else None, "value": post(r.v)}
        for r in rows
    ]
    return {"metric": metric, "interval": interval, "window_days": days,
            "timezone": _IST, "series": series}


@router.get("/pivot")
async def run_pivot(
    metric: str = Query("runs"),
    dimension: str = Query("model"),
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(20, ge=1, le=100),
    repository_id: Optional[str] = Query(None),
    model: Optional[str] = Query(None),
    agent: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """One metric grouped by one dimension, tenant-scoped (atlas #262).

    Run-level dimensions {repository, workspace, model, agent, status, session_source} support
    all run metrics; event dimensions {tool, event_type} support {runs (calls), tokens,
    error_rate}. Powers the dashboard breakdowns and the per-user/agent leaderboard."""
    is_run_dim = dimension in _RUN_DIMS
    is_event_dim = dimension in ("tool", "event_type")
    if not (is_run_dim or is_event_dim):
        raise HTTPException(status_code=422, detail="unknown dimension")

    # Validate the metric up front (before the access check) so bad input is a
    # deterministic 422 regardless of what the caller can see.
    ev_metrics = {
        "runs": (func.count(), lambda v: int(v or 0)),
        "tokens": (func.coalesce(func.sum(AgentTraceEvent.tokens), 0), lambda v: int(v or 0)),
        "error_rate": (func.avg(case((AgentTraceEvent.is_error == True, 1.0), else_=0.0)),  # noqa: E712
                       lambda v: round(float(v), 3) if v is not None else 0.0),
    }
    if is_run_dim:
        m = _run_metric(metric)
        if m is None:
            raise HTTPException(status_code=422, detail="unknown metric")
    else:
        m = ev_metrics.get(metric)
        if m is None:
            raise HTTPException(
                status_code=422,
                detail="event dimensions support metrics: runs, tokens, error_rate",
            )
    expr, post = m

    repo_ids = _accessible_repo_ids(db, current_user)
    if not repo_ids:
        return {"metric": metric, "dimension": dimension, "window_days": days, "rows": []}
    since = func.now() - timedelta(days=days)

    if is_run_dim:
        col = _RUN_DIMS[dimension]
        filters = _run_filters(repo_ids, since=since, repository_id=repository_id,
                               model=model, agent=agent, status=status)
        rows = (
            db.query(col.label("k"), expr.label("v"))
            .filter(*filters)
            .group_by(col)
            .order_by(expr.desc())
            .limit(limit)
            .all()
        )
        out = [{"key": _stringify(r.k), "label": _stringify(r.k), "value": post(r.v)} for r in rows]
        _label_dims(db, dimension, out)
        return {"metric": metric, "dimension": dimension, "window_days": days, "rows": out}

    # event dimension (tool / event_type)
    col = AgentTraceEvent.tool_name if dimension == "tool" else AgentTraceEvent.type
    filters = [AgentRun.repository_id.in_(repo_ids), AgentRun.started_at >= since, col.isnot(None)]
    rows = (
        db.query(col.label("k"), expr.label("v"))
        .join(AgentRun, AgentTraceEvent.run_id == AgentRun.id)
        .filter(*filters)
        .group_by(col)
        .order_by(expr.desc())
        .limit(limit)
        .all()
    )
    out = [{"key": _stringify(r.k), "label": _stringify(r.k), "value": post(r.v)} for r in rows]
    return {"metric": metric, "dimension": dimension, "window_days": days, "rows": out}


@router.post("/backfill-rollups")
async def backfill_rollups(
    limit: int = Query(1000, ge=1, le=5000),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """One-time, idempotent backfill of the denormalized run rollups the ingest path used to
    leave NULL (atlas #262) — error/tool/subagent counts, token split, cost_is_exact,
    spec_stale_at_close. Recomputes from each run's stored events, scoped to the caller's
    accessible repos plus unattributed (repo-less) runs. Safe to re-run."""
    repo_ids = _accessible_repo_ids(db, current_user)
    q = db.query(AgentRun)
    if repo_ids:
        q = q.filter(or_(AgentRun.repository_id.in_(repo_ids), AgentRun.repository_id.is_(None)))
    else:
        q = q.filter(AgentRun.repository_id.is_(None))
    runs = q.order_by(AgentRun.started_at.desc()).limit(limit).all()
    processed = 0
    for run in runs:
        try:
            run_lifecycle.apply_event_rollups(db, run)
            processed += 1
        except Exception as e:  # pragma: no cover - one bad run must not abort the batch
            logger.debug("backfill rollups skipped for run %s: %s", run.id, e)
    db.commit()
    return {"processed": processed, "requested_limit": limit}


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
    _require_run_access(db, ar, current_user)
    _require_run_access(db, br, current_user)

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


# ── Loop / churn detection (atlas #235) ──────────────────────────────────────
# Livelock / non-progress detection: the signal is repetition WITHOUT progress, not
# repetition alone (healthy iteration repeats too). The DISCRIMINATOR is error-signature
# stagnation — the SAME failure recurring back-to-back — which is inherently failure-
# coupled (a benign repeated query can't trigger it) and treats errors that keep
# CHANGING as progress, not a loop (even across many test→fail→edit cycles). Layered
# over a run's ordered events, reusing _step_key:
#   1. error-signature stagnation (THE flag driver) — longest run of the same error
#      signature among failures.
#   2. failing-step stagnation — names WHICH step is stuck (evidence; a subset of #1).
#   3. progress backstop — a linked PR / recorded outcome means the run shipped.
#   4. test→fail→edit cycles + dominant motif (period ≥ 2) — reported counts/evidence;
#      a repeated *successful* cycle is not churn, so neither flags on its own.
# Flag "likely looping" = error-signature streak ≥ K AND no progress artifact. Advisory:
# exposes its evidence, never auto-aborts. K is a conservative default to calibrate on
# labelled runs. error_type is unpopulated by ingest, so the error signature derives
# from the normalized error preview text (the guaranteed-available signal).

CHURN_MIN_REPEAT = 3          # failing-step streak / test-fail-edit loop this long = a loop
CHURN_MIN_ERROR_STREAK = 2    # min streak for the informational error-taxonomy signature
_MOTIF_MAX_PERIOD = 6         # longest cycle length we scan for

_TEST_CMD_RE = re.compile(
    r"\b(pytest|py\.test|unittest|tox|jest|vitest|mocha|"
    r"go\s+test|cargo\s+test|rspec|phpunit|"
    r"(?:npm|yarn|pnpm)\s+(?:run\s+)?test)\b",
    re.I,
)
_ERR_TAG_RE = re.compile(r"</?tool_use_error>")
_ERR_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I
)
_ERR_HEX_RE = re.compile(r"0x[0-9a-f]+", re.I)
_ERR_PATH_RE = re.compile(r"(?:/[\w.\-]+)+")
_ERR_NUM_RE = re.compile(r"\d+")
_ERR_WS_RE = re.compile(r"\s+")


def _is_test_run(event) -> bool:
    if getattr(event, "tool_name", None) != "Bash":
        return False
    cmd = _payload_dict(event).get("command") or ""
    return bool(_TEST_CMD_RE.search(str(cmd)))


def _is_edit(event) -> bool:
    return getattr(event, "tool_name", None) in ("Edit", "MultiEdit", "Write")


def _error_signature(text: Optional[str]) -> str:
    """Collapse an error message to a stable signature so the SAME failure recurring is
    detectable even when line numbers / paths / hex / uuids / durations vary."""
    if not text:
        return ""
    s = _ERR_TAG_RE.sub(" ", text.lower())
    s = _ERR_UUID_RE.sub(" ", s)
    s = _ERR_HEX_RE.sub(" ", s)
    s = _ERR_PATH_RE.sub(" ", s)
    s = _ERR_NUM_RE.sub(" ", s)
    s = _ERR_WS_RE.sub(" ", s).strip()
    return s[:160]


def _step_token(event) -> str:
    """Compact string form of _step_key, for motif matching over the timeline."""
    _t, tool, key = _step_key(event)
    return f"{tool or ''}:{key if key is not None else ''}"


def _dominant_motif(seq: list) -> dict:
    """Longest run of a consecutively-repeated block in the step-token sequence.

    Returns {steps, period, repeat_count}; repeat_count 1 means "no repetition".
    O(max_period * n * period) — fine for a single run's few-thousand steps.
    """
    best = {"steps": [], "period": 0, "repeat_count": 1}
    n = len(seq)
    for p in range(1, _MOTIF_MAX_PERIOD + 1):
        i = 0
        while i + p <= n:
            reps = 1
            while (
                i + p * (reps + 1) <= n
                and seq[i + p * reps : i + p * (reps + 1)] == seq[i : i + p]
            ):
                reps += 1
            if reps >= 2 and reps > best["repeat_count"]:
                best = {"steps": seq[i : i + p], "period": p, "repeat_count": reps}
                i += p * reps  # skip past the block we just measured
            else:
                i += 1
    return best


def _error_stagnation(events: list) -> dict:
    """Longest consecutive streak of the same error signature among is_error events."""
    sigs = [_error_signature(getattr(e, "preview", None)) for e in events
            if getattr(e, "is_error", False)]
    sigs = [s for s in sigs if s]
    if not sigs:
        return {"max_streak": 0, "signature": None, "distinct": 0, "total": 0}
    max_streak = cur = 1
    best_sig = sigs[0]
    for a, b in zip(sigs, sigs[1:]):
        if a == b:
            cur += 1
            if cur > max_streak:
                max_streak, best_sig = cur, b
        else:
            cur = 1
    return {
        "max_streak": max_streak,
        "signature": best_sig if max_streak >= CHURN_MIN_ERROR_STREAK else None,
        "distinct": len(set(sigs)),
        "total": len(sigs),
    }


def _test_fail_edit_cycles(events: list) -> int:
    """Count generate→test→fail→edit cycles: a failing test run, an edit, then the next
    test run. The canonical 'stuck in a loop' shape (counted on the re-run)."""
    cycles = 0
    pending_test = failing = edited = False
    for e in events:
        if _is_test_run(e):
            if failing and edited:
                cycles += 1
            pending_test, failing, edited = True, False, False
            continue
        if pending_test and getattr(e, "is_error", False):
            failing, pending_test = True, False
            continue
        if failing and _is_edit(e):
            edited = True
    return cycles


def _failing_step_stagnation(events: list) -> dict:
    """The coupled loop signal: the SAME step failing the SAME way, back-to-back.

    Each error is attributed to the step that produced it (the nearest preceding
    tool_use), keyed by (step token, error signature). The longest consecutive streak
    of one such key is the loop count — this couples repetition AND failure AND
    stagnation into ONE signal, so a benign repeated query + an unrelated error
    elsewhere can't read as a loop (repetition and failure must co-occur on the same
    failing step). Returns {max_streak, step, signature, total_failures}.
    """
    keys: list = []
    last_tool_token: Optional[str] = None
    for e in events:
        if getattr(e, "type", None) == "tool_use" and getattr(e, "tool_name", None):
            last_tool_token = _step_token(e)
        if getattr(e, "is_error", False):
            keys.append((last_tool_token, _error_signature(getattr(e, "preview", None))))
    if not keys:
        return {"max_streak": 0, "step": None, "signature": None, "total_failures": 0}
    max_streak = cur = 1
    best = keys[0]
    for a, b in zip(keys, keys[1:]):
        if a == b:
            cur += 1
            if cur > max_streak:
                max_streak, best = cur, b
        else:
            cur = 1
    return {
        "max_streak": max_streak,
        "step": best[0] if max_streak >= 2 else None,
        "signature": best[1] if max_streak >= 2 else None,
        "total_failures": len(keys),
    }


def analyze_churn(events: list, *, has_progress_artifact: bool) -> dict:
    """Compute a run's churn signals + an advisory 'likely looping' flag.

    The flag is driven ONLY by failure-coupled signals — the same step failing the same
    way back-to-back (``_failing_step_stagnation``) or repeated test→fail→edit cycles.
    A repeated *successful* cycle (e.g. paginating a query) is NOT churn, so the generic
    dominant motif is reported as evidence but never flags on its own. Pure over an
    ordered event list (each event exposes type / tool_name / payload / is_error /
    preview) — see the section docstring for the algorithm."""
    action_seq = [_step_token(e) for e in events
                  if getattr(e, "type", None) == "tool_use" and getattr(e, "tool_name", None)]
    motif = _dominant_motif(action_seq)
    cycles = _test_fail_edit_cycles(events)
    failing = _failing_step_stagnation(events)
    err = _error_stagnation(events)

    # THE DISCRIMINATOR: the same error signature recurring back-to-back. This is
    # inherently failure-coupled (it's about errors), so a benign repeated query can't
    # trigger it; and errors that keep CHANGING (streak of 1) read as progress, not a
    # loop — even across many test→fail→edit cycles. It subsumes failing-step stagnation
    # (same-step-same-error ⊆ same-error), which we keep only to name the stuck step.
    error_streak = err["max_streak"]
    loop_signal = error_streak >= CHURN_MIN_REPEAT
    likely_looping = loop_signal and not has_progress_artifact

    # Evidence-only (never flags on its own): a period ≥ 2 motif is a "cycle"; a single
    # repeated tool is not. test→fail→edit cycles are a count, not a verdict.
    motif_cycle_reps = motif["repeat_count"] if motif["period"] >= 2 else 1
    churn_score = error_streak

    reasons: list = []
    if loop_signal:
        stuck = f" (stuck step: {failing['step']})" if failing["step"] else ""
        reasons.append(f"same error {error_streak}× in a row: {err['signature']!r}{stuck}")
        if has_progress_artifact:
            reasons.append("…but a progress artifact (PR/outcome) exists — not flagged")
    if cycles >= CHURN_MIN_REPEAT:
        reasons.append(f"{cycles} test→fail→edit cycles (evidence)")
    if motif_cycle_reps >= CHURN_MIN_REPEAT:
        reasons.append(f"cycle {motif['steps']} repeated {motif['repeat_count']}× (evidence)")

    return {
        "churn_score": churn_score,
        "likely_looping": likely_looping,
        "error_stagnation": err,
        "failing_step": failing,
        "test_fail_edit_cycles": cycles,
        "dominant_motif": motif,
        "has_progress_artifact": has_progress_artifact,
        "reasons": reasons,
        "thresholds": {"min_repeat": CHURN_MIN_REPEAT},
    }


@router.get("/{run_id}/churn")
async def get_run_churn(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Per-run loop/churn analysis (atlas #235) — advisory 'likely looping' signal.

    See ``analyze_churn``: motif/periodicity + error-signature stagnation (the required
    discriminator) + a progress backstop. Tenant-scoped: a run in a repo the caller
    cannot access is 404 (never leaked)."""
    try:
        run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    except Exception:
        run = None  # malformed UUID — not found, not a 500
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    _require_run_access(db, run, current_user)

    events = (
        db.query(AgentTraceEvent)
        .filter(AgentTraceEvent.run_id == run.id)
        .order_by(AgentTraceEvent.seq)
        .all()
    )

    # Progress artifact: the run shipped something (a linked PR on its issue) or
    # recorded a terminal outcome. (AC-status-change is a future enhancer.)
    has_pr = False
    if run.issue_id:
        has_pr = (
            db.query(LinkedPullRequest.id)
            .filter(LinkedPullRequest.issue_id == run.issue_id)
            .first()
            is not None
        )
    has_progress = bool(has_pr or (run.outcome or "").strip())

    return {
        "run_id": str(run.id),
        "status": run.status,
        "event_count": len(events),
        **analyze_churn(events, has_progress_artifact=has_progress),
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
    _require_run_access(db, run, current_user)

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


def _load_event_for_run(db: Session, run_id: str, event_id: str, current_user: User) -> AgentTraceEvent:
    """Resolve an event that belongs to the given run (tenant-guarded), or 404."""
    try:
        run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    except Exception:
        run = None  # malformed UUID — not found, not a 500
    if not run:
        raise HTTPException(status_code=404, detail="Event not found for this run")
    _require_run_access(db, run, current_user)
    try:
        event = (
            db.query(AgentTraceEvent)
            .filter(AgentTraceEvent.id == event_id, AgentTraceEvent.run_id == run_id)
            .first()
        )
    except Exception:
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

    _load_event_for_run(db, run_id, event_id, current_user)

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
    _load_event_for_run(db, run_id, event_id, current_user)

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
