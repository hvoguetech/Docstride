"""Live fleet 'now' view (nhi.12) — the agent fleet at this instant.

The run inspector (nhi.5/nhi.10) is retrospective: it replays one finished run.
This router is the live counterpart — a single snapshot of every agent that is
running *right now*, what bead/issue it claimed, whether that issue's claim-lock
has gone stale, and the controls to force-release a stuck lock.

Three endpoints (all under ``/api/v1/fleet``):

- ``GET ""``           — the fleet snapshot: active runs + a summary strip.
- ``POST /force-release-lock`` — owner/admin clears an issue's claim-lock.
- ``GET /stream``      — SSE liveness, reusing ``run_stream.subscribe_fleet()``.

Multi-tenant scoping is deferred to nhi.9.3: for now the snapshot lists every
active run regardless of caller, and ``run_age``/``lock_age`` are computed
server-side so the client renders without clock-skew math.
"""

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.responses import StreamingResponse

from ..core.config import settings
from ..core.database import get_db
from ..core.security import verify_token
from ..middleware.auth import get_current_user_optional, get_current_user_or_api_key
from ..models.user import User
from ..models.agent_trace import AgentRun, RunBead
from ..models.issue import Issue
from ..models.repository import Repository
from ..models.document import SpecSection
from ..models.workspace import Workspace
from ..rbac.enforcer import get_user_roles
from ..services import run_stream

logger = logging.getLogger(__name__)

# An issue claim-lock older than this is "stuck" — the agent likely died/forgot
# to release it, so the lock is blocking the bead without active work behind it.
STUCK_LOCK_TTL_SECS = 4 * 60 * 60  # 4h

# Heartbeat cadence for idle SSE connections (mirrors runs.stream_run).
STREAM_KEEPALIVE_SECS = 15.0

router = APIRouter()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _age_seconds(ts: Optional[datetime]) -> Optional[float]:
    """Seconds elapsed since ``ts`` (tz-aware), or None when unset.

    Postgres timestamptz columns come back tz-aware; guard naive values (e.g. a
    server_default rendered without tz) by assuming UTC so subtraction never
    raises.
    """
    if ts is None:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (_now() - ts).total_seconds()


def _repo_slug(repo: Optional[Repository]) -> Optional[str]:
    """``owner/name`` display slug for a repository (owner-less repos fall back to name)."""
    if repo is None:
        return None
    owner = repo.owner.username if repo.owner else None
    return f"{owner}/{repo.name}" if owner else repo.name


def _resolve_repo(db: Session, issue: Optional[Issue]) -> tuple[Optional[Repository], Optional[str]]:
    """Resolve an issue's repository and its ``owner/name`` slug for display."""
    if issue is None or issue.repository_id is None:
        return None, None
    repo = db.query(Repository).filter(Repository.id == issue.repository_id).first()
    return (repo, _repo_slug(repo)) if repo is not None else (None, None)


def _assigned_section_title(db: Session, issue: Optional[Issue], agent_name: Optional[str]) -> Optional[str]:
    """Best-effort: the spec section this run is working.

    Prefer a section linked to the issue whose ``assigned_agent`` matches the
    run's agent_name; fall back to any section linked to the issue. Returns the
    section title (human-resolvable label) or None.
    """
    if issue is None:
        return None
    q = db.query(SpecSection).filter(SpecSection.linked_issue_id == issue.id)
    sections = q.order_by(SpecSection.position).all()
    if not sections:
        return None
    if agent_name:
        for sec in sections:
            if sec.assigned_agent and sec.assigned_agent == agent_name:
                return sec.title
    # No agent match — surface the first linked section as the likely target.
    return sections[0].title


def _blocked_bead_count(db: Session, repo_ids) -> int:
    """Count 'blocked' issues within the caller's repos (Postgres). Never raise."""
    try:
        if not repo_ids:
            return 0
        return (
            db.query(Issue)
            .filter(Issue.status == "blocked", Issue.repository_id.in_(repo_ids))
            .count()
        )
    except Exception as e:  # pragma: no cover
        logger.debug("fleet: blocked count skipped: %s", e)
        return 0


def _accessible_repo_ids(db: Session, user: User) -> set:
    """Repository ids the caller may see in the fleet: repos they own + repos in workspaces
    they're a member of — mirrors core.access.ensure_repo_access (owner OR workspace role).
    Tenant-scoping for the fleet view so it never leaks other tenants' running agents."""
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


def _fleet_frame_allowed(payload: dict, accessible_repo_ids: set) -> bool:
    """Tenant scope for the fleet SSE (7i5.8): a frame is visible only if it is tagged
    (``_repo_id``, set by run_stream) with a repo the caller can access. Fail-closed — an
    untagged frame is dropped, so a run we can't attribute to one of the caller's repos
    never leaks across tenants (the global fleet topic mirrors every run's events)."""
    if not isinstance(payload, dict):
        return False
    rid = payload.get("_repo_id")
    return bool(rid) and rid in accessible_repo_ids


def _unattributed_item(run: AgentRun) -> dict:
    """A running run we can't place in any repo (no issue, no ``repository_id``). Surfaced
    to its owner so 'working but unreported' agents aren't invisible."""
    return {
        "run_id": str(run.id),
        "agent_name": run.agent_name,
        "model": run.model,
        "session_id": run.session_id,
        "started_at": str(run.started_at) if run.started_at else None,
        "run_age_seconds": _age_seconds(run.started_at),
        "last_seen_seconds": _age_seconds(getattr(run, "last_seen", None)),
    }


def _fleet_snapshot(db: Session, repo_ids: set, *, unlinked_for_user_id=None) -> dict:
    """Build the fleet snapshot scoped to ``repo_ids`` (the caller's accessible repos):
    active runs attributable to those repos + a matching summary strip.

    A run is attributed to a repo via its linked issue OR — when it has no issue yet — its
    own denormalized ``repository_id`` (stamped at bind time). A run attributable to a repo
    the caller can't access is omitted (never leak other tenants).

    ``unlinked_for_user_id``: the caller's OWN running runs with no attribution at all (no
    issue, no ``repository_id``, no bead link) are returned in the ``unattributed`` bucket —
    agents that are working but can't be placed in a repo. They can't be tenant-scoped, so
    only the caller's own are ever surfaced; ``summary.unlinked_runs`` mirrors its size."""
    unattributed = []
    if unlinked_for_user_id is not None:
        orphan_runs = (
            db.query(AgentRun)
            .filter(
                AgentRun.status == "running",
                AgentRun.agent_user_id == unlinked_for_user_id,
                AgentRun.issue_id.is_(None),
                AgentRun.repository_id.is_(None),
                ~db.query(RunBead).filter(RunBead.run_id == AgentRun.id).exists(),
            )
            .order_by(AgentRun.started_at.desc())
            .all()
        )
        unattributed = [_unattributed_item(r) for r in orphan_runs]

    if not repo_ids:
        return {
            "runs": [],
            "unattributed": unattributed,
            "summary": {"active_runs": 0, "waiting": 0, "in_progress": 0, "blocked": 0,
                        "stuck": 0, "unlinked_runs": len(unattributed)},
            "stuck_ttl_seconds": STUCK_LOCK_TTL_SECS,
            "heartbeat_timeout_seconds": settings.RUN_HEARTBEAT_TIMEOUT_SECS,
            "as_of": str(_now()),
        }

    runs = (
        db.query(AgentRun)
        # Include 'waiting' (paused awaiting a human decision) so a blocked session stays
        # visible as "waiting" instead of vanishing / being reaped as stale. (#221)
        .filter(AgentRun.status.in_(("running", "waiting")))
        .order_by(AgentRun.started_at.desc())
        .all()
    )

    items = []
    stuck_count = 0
    for run in runs:
        # The run's primary bead/issue. Prefer the denormalized issue_id; fall
        # back to the most recent RunBead link for sessions bound post-open.
        issue = None
        if run.issue_id:
            issue = db.query(Issue).filter(Issue.id == run.issue_id).first()
        if issue is None:
            link = (
                db.query(RunBead)
                .filter(RunBead.run_id == run.id, RunBead.issue_id.isnot(None))
                .order_by(RunBead.claimed_at.desc())
                .first()
            )
            if link and link.issue_id:
                issue = db.query(Issue).filter(Issue.id == link.issue_id).first()

        repo, repo_slug = _resolve_repo(db, issue)
        # No linked issue (or its repo is gone): fall back to the run's own denormalized
        # repository_id (stamped at bind time) so a running agent that hasn't claimed an
        # issue still shows, attributed to the repo it's bound to.
        if repo is None and run.repository_id is not None:
            repo = db.query(Repository).filter(Repository.id == run.repository_id).first()
            repo_slug = _repo_slug(repo)

        # Tenant scoping: only surface runs attributable to a repo the caller can access.
        # A run with NO attribution at all is handled by the ``unattributed`` bucket above.
        if repo is None or repo.id not in repo_ids:
            continue
        lock_age = _age_seconds(issue.locked_at) if issue else None
        is_stuck = bool(
            issue
            and issue.is_locked
            and lock_age is not None
            and lock_age > STUCK_LOCK_TTL_SECS
        )
        if is_stuck:
            stuck_count += 1

        items.append({
            "run_id": str(run.id),
            "session_id": run.session_id,
            "repository_id": str(repo.id) if repo else None,
            "status": run.status,
            "waiting": run.status == "waiting",
            "agent_name": run.agent_name,
            "model": run.model,
            "started_at": str(run.started_at) if run.started_at else None,
            "run_age_seconds": _age_seconds(run.started_at),
            # Liveness: seconds since the last heartbeat/event. The UI flags a row as
            # "idle" past the heartbeat timeout; the reaper flips it to 'stale' (off this
            # list) once it's truly abandoned.
            "last_seen_seconds": _age_seconds(getattr(run, "last_seen", None)),
            "issue_number": issue.number if issue else None,
            "issue_title": issue.title if issue else None,
            "repo": repo_slug,
            "assigned_section": _assigned_section_title(db, issue, run.agent_name),
            "issue_locked": bool(issue.is_locked) if issue else False,
            "lock_age_seconds": lock_age,
            "lock_reason": issue.lock_reason if issue else None,
            "stuck": is_stuck,
        })

    # ── Summary strip (scoped to the caller's repos) ──
    waiting_count = sum(1 for i in items if i["waiting"])
    active_runs = len(items) - waiting_count  # 'running' runs the caller can see
    in_progress = (
        db.query(Issue)
        .filter(Issue.is_locked == True, Issue.repository_id.in_(repo_ids))  # noqa: E712
        .count()
    )
    blocked = _blocked_bead_count(db, repo_ids)

    return {
        "runs": items,
        "unattributed": unattributed,
        "summary": {
            "active_runs": active_runs,
            "waiting": waiting_count,
            "in_progress": in_progress,
            "blocked": blocked,
            "stuck": stuck_count,
            "unlinked_runs": len(unattributed),
        },
        "stuck_ttl_seconds": STUCK_LOCK_TTL_SECS,
        "heartbeat_timeout_seconds": settings.RUN_HEARTBEAT_TIMEOUT_SECS,
        "as_of": str(_now()),
    }


@router.get("")
async def get_fleet(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Fleet snapshot — active runs + a summary strip, scoped to the repos the caller can
    access (repos they own or whose workspace they belong to). Never leaks other tenants'
    running agents."""
    return _fleet_snapshot(
        db, _accessible_repo_ids(db, current_user),
        unlinked_for_user_id=current_user.id,
    )


class ForceReleaseLockRequest(BaseModel):
    issue_number: int
    owner: str
    repo: str
    reason: Optional[str] = None


@router.post("/force-release-lock")
async def force_release_lock(
    data: ForceReleaseLockRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Owner/admin clears an issue's claim-lock (Issue.is_locked et al.).

    The spec *content* lock is the separate Postgres Document.is_locked (managed via the
    document lock/unlock endpoints). RBAC: roles are keyed by the repository's real
    workspace slug, not the owner username; only owner/admin may force-release.
    """
    repository = (
        db.query(Repository)
        .join(User, Repository.owner_id == User.id)
        .filter(User.username == data.owner, Repository.name == data.repo)
        .first()
    )
    if not repository:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Repository not found")

    # RBAC: only owner or admin can force-release — roles keyed by the workspace slug.
    workspace = db.query(Workspace).filter(Workspace.id == repository.workspace_id).first()
    workspace_slug = workspace.slug if workspace else None
    user_roles = get_user_roles(current_user.username, workspace_slug) if workspace_slug else []
    if not any(r in ("owner", "admin") for r in user_roles):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owners and admins can force-release issue locks",
        )

    issue = db.query(Issue).filter(
        Issue.repository_id == repository.id,
        Issue.number == data.issue_number,
    ).first()
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")

    # Clear the issue claim-lock.
    issue.is_locked = False
    issue.locked_by_id = None
    issue.locked_at = None
    issue.lock_reason = None
    db.commit()
    db.refresh(issue)

    # Nudge the live fleet view so the unlocked state shows up without a refresh.
    try:
        run_stream.publish_fleet({
            "type": "lock_released",
            "issue_number": issue.number,
            "repo": f"{data.owner}/{data.repo}",
            "by": current_user.username,
            "reason": data.reason,
        }, repo_id=repository.id)
    except Exception:  # pragma: no cover - streaming is non-critical
        logger.debug("fleet lock_released publish skipped for issue %s", issue.number)

    return {
        "issue_number": issue.number,
        "is_locked": issue.is_locked,
        "locked_by_id": str(issue.locked_by_id) if issue.locked_by_id else None,
        "locked_at": str(issue.locked_at) if issue.locked_at else None,
        "lock_reason": issue.lock_reason,
        "released_by": current_user.username,
    }


@router.get("/stream")
async def stream_fleet(
    request: Request,
    token: Optional[str] = Query(
        None,
        description=(
            "JWT access token for EventSource clients, which cannot set an "
            "Authorization header. Equivalent to a Bearer token."
        ),
    ),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """Live SSE feed of fleet changes (nhi.12), reusing ``run_stream.subscribe_fleet``.

    The fleet topic receives every run's published events (telemetry ingest /
    transcript backfill mirror onto it) plus fleet-only lifecycle frames
    (``run_opened`` / ``run_closed`` / ``lock_released``). The client treats any
    frame as a hint to refetch ``GET /fleet`` for the authoritative snapshot.

    Auth: ``EventSource`` cannot attach an Authorization header, so this accepts
    the JWT access token as a ``?token=`` query param; a header bearer token
    (non-browser callers) still resolves via the optional dependency.
    """
    if current_user is None and token:
        user_id = verify_token(token, token_type="access")
        if user_id:
            current_user = db.query(User).filter(User.id == user_id).first()
    if current_user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    # Snapshot the caller's accessible repos NOW (before closing the session); the fleet
    # stream filters every frame against this set so it can't leak other tenants' runs (7i5.8).
    accessible_repo_ids = {str(rid) for rid in _accessible_repo_ids(db, current_user)}

    # Don't hold the DB session open for the life of the stream.
    db.close()

    async def event_generator():
        queue = run_stream.subscribe_fleet()
        try:
            yield f"data: {json.dumps({'type': 'connected', 'topic': 'fleet'})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(
                        queue.get(), timeout=STREAM_KEEPALIVE_SECS
                    )
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                # Tenant scope: drop frames for repos this caller can't access (7i5.8),
                # then strip the internal routing key before sending.
                if not _fleet_frame_allowed(payload, accessible_repo_ids):
                    continue
                payload = {k: v for k, v in payload.items() if k != "_repo_id"}
                yield f"data: {json.dumps(payload, default=str)}\n\n"
        finally:
            run_stream.unsubscribe_fleet(queue)

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(
        event_generator(), media_type="text/event-stream", headers=headers
    )
