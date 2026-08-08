"""Agent run lifecycle endpoints (nhi.2).

Open/close runs and read them back. These back the capture hooks (SessionStart ->
open, SessionEnd -> close-by-session) and the future inspector reads. Run<->bead
binding happens at claim time (see agent.claim_issue); these endpoints manage the
run envelope itself.
"""

import asyncio
import json
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, or_, and_
from sqlalchemy.orm import Session
from starlette.responses import StreamingResponse

from ..core.config import settings
from ..core.database import get_db
from ..core.security import verify_token
from ..middleware.auth import get_current_user_optional, get_current_user_or_api_key
from ..models.user import User
from ..models.agent_trace import AgentRun, AgentTraceEvent, RunBead
from ..models.decision import Decision
from ..models.issue import Issue
from ..models.repository import Repository
from ..models.workspace import Workspace
from ..rbac.enforcer import get_user_roles
from ..services import run_lifecycle
from ..services import transcript_parser
from ..services import decision_capture
from ..services import run_stream
from ..services import run_control
from ..services.object_store import blob_store, truncate_preview, PREVIEW_LIMIT

logger = logging.getLogger(__name__)

# Heartbeat cadence for idle SSE connections — keeps proxies/load balancers from
# reaping the connection and lets the client notice a dead server.
STREAM_KEEPALIVE_SECS = 15.0

router = APIRouter()

# Marker stamped into payload for events that came from a parsed transcript, so
# re-ingest can authoritatively replace exactly those rows (see ingest_transcript).
TRANSCRIPT_SOURCE = "transcript"


def _event_dict(e: AgentTraceEvent) -> dict:
    return {
        "id": str(e.id),
        "seq": e.seq,
        "parent_event_id": str(e.parent_event_id) if e.parent_event_id else None,
        "type": e.type,
        "role": e.role,
        "message_subtype": e.message_subtype,
        "tool_name": e.tool_name,
        "payload": e.payload,
        "preview": e.preview,
        "has_blob": bool(e.blob_key),
        "is_error": e.is_error,
        "tokens": e.tokens,
        "duration_ms": e.duration_ms,
        "turn_index": e.turn_index,
        "started_at": str(e.started_at) if e.started_at else None,
        "created_at": str(e.created_at) if e.created_at else None,
    }


class RunOpenRequest(BaseModel):
    session_id: Optional[str] = None
    agent_name: Optional[str] = None
    model: Optional[str] = None
    git_branch: Optional[str] = None
    git_commit: Optional[str] = None
    cwd: Optional[str] = None
    # optional task correlation so any agent (web-user / MCP / codex) can link its run
    # to a task at open time, not only via /agent/claim-issue.
    owner: Optional[str] = None
    repo: Optional[str] = None
    issue_number: Optional[int] = None
    bead_ref: Optional[str] = None


class RunCloseRequest(BaseModel):
    status: str = "completed"  # completed | failed | aborted
    outcome: Optional[str] = None


class CloseBySessionRequest(BaseModel):
    session_id: str
    status: str = "completed"
    outcome: Optional[str] = None


class IngestTranscriptRequest(BaseModel):
    # Cloud topology: the agent's transcript lives on the developer's machine, not
    # on the API server, so the hook UPLOADS the body here. transcript_text wins.
    transcript_text: Optional[str] = None
    # Local/shared-filesystem fallback: a path the server can read directly.
    # Falls back to run.raw_transcript_key (captured by the Stop/SessionEnd hooks).
    transcript_path: Optional[str] = None


def _epic_subtree_issue_ids(db: Session, root_id, max_nodes: int = 2000) -> list:
    """The epic + all descendant issue ids (BFS over issue_graph parent links). Bounded."""
    from ..services import issue_graph
    seen = {root_id}
    frontier = [root_id]
    while frontier and len(seen) < max_nodes:
        nxt = []
        for pid in frontier:
            for child in issue_graph.get_children(db, pid):
                if child.id not in seen:
                    seen.add(child.id)
                    nxt.append(child.id)
        frontier = nxt
    return list(seen)


def _run_summary(db: Session, run: AgentRun) -> dict:
    event_count = db.query(AgentTraceEvent).filter(AgentTraceEvent.run_id == run.id).count()
    # Turns-per-run: one assistant model response = one turn. Prefer the denormalized
    # rollup (run.turn_count, set at transcript ingest); fall back to a live max over
    # AgentTraceEvent.turn_index for runs ingested before that rollup existed. None until
    # a transcript is ingested (live-only runs carry no turn structure yet).
    turns = run.turn_count
    if turns is None:
        max_turn = (
            db.query(func.max(AgentTraceEvent.turn_index))
            .filter(AgentTraceEvent.run_id == run.id)
            .scalar()
        )
        turns = (max_turn + 1) if max_turn is not None else None
    links = db.query(RunBead).filter(RunBead.run_id == run.id).all()
    beads = []
    for link in links:
        issue_number = None
        if link.issue_id:
            iss = db.query(Issue).filter(Issue.id == link.issue_id).first()
            issue_number = iss.number if iss else None
        beads.append({
            "issue_id": str(link.issue_id) if link.issue_id else None,
            "issue_number": issue_number,
            "bead_external_ref": link.bead_external_ref,
            "claimed_at": str(link.claimed_at) if link.claimed_at else None,
        })
    return {
        "run_id": str(run.id),
        "session_id": run.session_id,
        "agent_name": run.agent_name,
        "agent_user_id": str(run.agent_user_id) if run.agent_user_id else None,
        "model": run.model,
        "status": run.status,
        "git_branch": run.git_branch,
        "git_commit": run.git_commit,
        "cwd": run.cwd,
        "started_at": str(run.started_at) if run.started_at else None,
        "ended_at": str(run.ended_at) if run.ended_at else None,
        "last_seen": str(run.last_seen) if getattr(run, "last_seen", None) else None,
        "outcome": run.outcome,
        "total_tokens": run.total_tokens,
        "total_cost": float(run.total_cost) if run.total_cost is not None else None,
        "event_count": event_count,
        "turns": turns,
        "beads": beads,
        # True when the run has no task linkage at all (no primary issue, no RunBead).
        # Surfaces orphan runs that report work but never reported which task.
        "unlinked": run.issue_id is None and not beads,
    }


@router.post("/open")
async def open_run(
    data: RunOpenRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Open a run for a session (idempotent per session_id). Returns the run."""
    run = run_lifecycle.open_run(
        db,
        session_id=data.session_id,
        agent_user_id=current_user.id,
        agent_name=data.agent_name or current_user.username,
        model=data.model,
        git_branch=data.git_branch,
        git_commit=data.git_commit,
        cwd=data.cwd,
    )
    run_lifecycle.autobind(
        db, run, owner=data.owner, repo=data.repo,
        issue_number=data.issue_number, bead_ref=data.bead_ref,
    )
    db.commit()
    db.refresh(run)
    return _run_summary(db, run)


class AgentRunRequest(BaseModel):
    """Launch an in-process coding agent against a repo's checkout and stream it to a run."""
    prompt: str
    owner: str                                # repo is resolved to a server-side checkout —
    repo: str                                 # the client never supplies a filesystem path
    model: Optional[str] = None
    allow_write: bool = False                 # gated by settings.CODING_AGENT_ALLOW_EXEC
    allow_bash: bool = False                  # gated by settings.CODING_AGENT_ALLOW_EXEC
    issue_number: Optional[int] = None        # optional task binding
    session_id: Optional[str] = None


@router.post("/agent")
async def launch_agent_run(
    data: AgentRunRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Launch a coding agent against ``owner/repo``'s local checkout and stream it to a run.

    Resolves the repo to a server-controlled checkout dir (never a client-supplied path),
    opens a run bound to the repo, enqueues the background agent task, and returns the run
    summary + ``stream_url`` immediately so the caller can subscribe to
    ``GET /runs/{id}/stream`` and watch tool calls + prose arrive live.

    Safety: ``allow_write`` / ``allow_bash`` are refused unless the server sets
    ``CODING_AGENT_ALLOW_EXEC`` — those tools execute wherever the worker runs, so an
    API-launched agent is read-only until an operator opts an isolated worker in.
    """
    from ..agent import is_enabled as agent_enabled
    from ..core.access import ensure_repo_access
    from ..services import agent_dispatcher, coding_agent_runner

    if not agent_enabled():
        raise HTTPException(
            status_code=400,
            detail="coding agent disabled: set ANTHROPIC_API_KEY and CODING_AGENT_ENABLED",
        )
    if (data.allow_write or data.allow_bash) and not settings.CODING_AGENT_ALLOW_EXEC:
        raise HTTPException(
            status_code=403,
            detail="write/bash tools are disabled for API-launched agents "
                   "(set CODING_AGENT_ALLOW_EXEC on an isolated worker to enable)",
        )

    repository = (
        db.query(Repository)
        .join(User, Repository.owner_id == User.id)
        .filter(User.username == data.owner, Repository.name == data.repo)
        .first()
    )
    if repository is None:
        raise HTTPException(status_code=404, detail=f"repository not found: {data.owner}/{data.repo}")
    ensure_repo_access(repository, current_user, db)

    workdir = coding_agent_runner.resolve_repo_workdir(data.owner, data.repo)
    if not workdir:
        raise HTTPException(
            status_code=400,
            detail=f"no local checkout for {data.owner}/{data.repo} — set "
                   "CODING_AGENT_WORKSPACE_ROOT to the directory holding repo checkouts",
        )

    run = run_lifecycle.open_run(
        db,
        session_id=data.session_id,
        agent_user_id=current_user.id,
        agent_name="coding-agent",
        model=data.model or settings.CODING_AGENT_MODEL,
        cwd=workdir,
    )
    run_lifecycle.autobind(db, run, owner=data.owner, repo=data.repo,
                           issue_number=data.issue_number)
    # Persist the run's engine binding so the worker rehydrates everything from run_id alone
    # (Inngest-clean: thin dispatch payload). No secrets here — the key resolves at run time.
    run.runtime = "coding_agent"
    run.engine_input = {
        "prompt": data.prompt,
        "workdir": workdir,
        "model": data.model,
        "allow_write": data.allow_write,
        "allow_bash": data.allow_bash,
    }
    db.commit()
    db.refresh(run)

    # Hand off to a worker by run_id only. Eager/inline drivers run it in-process (tests).
    agent_dispatcher.get_dispatcher().dispatch(str(run.id))

    summary = _run_summary(db, run)
    summary["stream_url"] = f"/api/v1/runs/{run.id}/stream"
    return summary


@router.post("/{run_id}/close")
async def close_run(
    run_id: str,
    data: RunCloseRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Close a specific run."""
    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    run_lifecycle.close_run(db, run, status=data.status, outcome=data.outcome)
    db.commit()
    db.refresh(run)
    # Tell per-run stream subscribers (so an open run-detail stream closes) AND the
    # live fleet view that the run closed. Best-effort, post-commit.
    try:
        repo_id = run_lifecycle.repo_id_for_run(db, run)
        run_stream.publish(
            str(run.id),
            {"type": "run_completed", "run_id": str(run.id), "status": run.status},
            repo_id=repo_id,
        )
        run_stream.publish_fleet(
            {"type": "run_closed", "run_id": str(run.id), "status": run.status},
            repo_id=repo_id,
        )
    except Exception:  # pragma: no cover - streaming is non-critical
        pass
    return _run_summary(db, run)


@router.post("/{run_id}/heartbeat")
async def heartbeat_run(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Liveness ping from a running agent. Bumps ``last_seen`` so the reaper doesn't mark
    the run stale, and pushes a fleet frame so the UI updates live. Idempotent and cheap —
    safe to call on a short interval. A non-running run is returned unchanged (no resurrect)."""
    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    run_lifecycle.touch_run(db, run)
    db.commit()
    db.refresh(run)
    if run.status == "running":
        try:
            run_stream.publish_fleet(
                {"type": "heartbeat", "run_id": str(run.id),
                 "last_seen": str(run.last_seen) if run.last_seen else None},
                repo_id=run_lifecycle.repo_id_for_run(db, run),
            )
        except Exception:  # pragma: no cover - streaming is non-critical
            pass
    return {"run_id": str(run.id), "status": run.status,
            "last_seen": str(run.last_seen) if run.last_seen else None}


@router.post("/close-by-session")
async def close_by_session(
    data: CloseBySessionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Close all running runs for a session (SessionEnd hook path)."""
    runs = run_lifecycle.close_by_session(
        db, data.session_id, status=data.status, outcome=data.outcome
    )
    db.commit()
    # Tell per-run stream subscribers (so open run-detail streams close) AND the
    # live fleet view that each run closed. Best-effort, post-commit.
    for r in runs:
        try:
            repo_id = run_lifecycle.repo_id_for_run(db, r)
            run_stream.publish(
                str(r.id),
                {"type": "run_completed", "run_id": str(r.id), "status": r.status},
                repo_id=repo_id,
            )
            run_stream.publish_fleet(
                {"type": "run_closed", "run_id": str(r.id), "status": r.status},
                repo_id=repo_id,
            )
        except Exception:  # pragma: no cover - streaming is non-critical
            pass
    return {"closed": len(runs), "run_ids": [str(r.id) for r in runs]}


def _require_run_operator(db: Session, run: AgentRun, user: User) -> None:
    """Operator authority for run control actions (7i5.6): owner/admin of the run's repo's
    workspace — mirrors fleet.force_release_lock. Raises 404 when the run can't be
    attributed to a repository, 403 when the caller lacks the role."""
    repo_id = run_lifecycle.repo_id_for_run(db, run)
    repo = db.query(Repository).filter(Repository.id == repo_id).first() if repo_id else None
    if repo is None:
        raise HTTPException(status_code=404, detail="Run is not attributable to a repository")
    workspace = db.query(Workspace).filter(Workspace.id == repo.workspace_id).first()
    workspace_slug = workspace.slug if workspace else None
    roles = get_user_roles(user.username, workspace_slug) if workspace_slug else []
    if not any(r in ("owner", "admin") for r in roles):
        raise HTTPException(status_code=403, detail="Only owners and admins can control runs")


class RunControlRequest(BaseModel):
    reason: Optional[str] = None


@router.post("/{run_id}/cancel")
async def cancel_run_endpoint(
    run_id: str,
    data: RunControlRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Operator soft-cancel (7i5.6): abort the run and free its bead's claim-lock.

    SOFT cancel — there is no server->agent channel yet (bead 1y4), so this does not kill a
    remote agent process; it stops attributing the work and frees the bead. RBAC: owner/admin
    of the run's repo's workspace.
    """
    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    _require_run_operator(db, run, current_user)
    issue = run_control.cancel_run(db, run, actor=current_user.username, reason=data.reason)
    db.commit()
    db.refresh(run)
    repo_id = run_lifecycle.repo_id_for_run(db, run)
    try:
        run_stream.publish(
            str(run.id),
            {"type": "run_completed", "run_id": str(run.id), "status": run.status},
            repo_id=repo_id,
        )
        run_stream.publish_fleet(
            {"type": "run_closed", "run_id": str(run.id), "status": run.status}, repo_id=repo_id
        )
        if issue is not None:
            run_stream.publish_fleet(
                {"type": "lock_released", "issue_number": issue.number}, repo_id=repo_id
            )
    except Exception:  # pragma: no cover - streaming is non-critical
        pass
    return {
        "run_id": str(run.id),
        "status": run.status,
        "issue_number": issue.number if issue else None,
        "cancelled_by": current_user.username,
    }


@router.post("/{run_id}/requeue")
async def requeue_run_endpoint(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Operator retry/re-dispatch (7i5.6): reopen+unblock the run's issue and free its lock
    so it re-enters the ready-queue for a fresh attempt. No auto-spawn — the next agent
    claims it; targeted re-dispatch needs the control channel (bead 1y4). RBAC: owner/admin
    of the run's repo's workspace.
    """
    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    _require_run_operator(db, run, current_user)
    issue = run_control.requeue_run(db, run, actor=current_user.username)
    if issue is None:
        raise HTTPException(status_code=400, detail="Run has no bound issue to requeue")
    db.commit()
    repo_id = run_lifecycle.repo_id_for_run(db, run)
    try:
        run_stream.publish_fleet(
            {"type": "lock_released", "issue_number": issue.number}, repo_id=repo_id
        )
    except Exception:  # pragma: no cover - streaming is non-critical
        pass
    return {
        "run_id": str(run.id),
        "issue_number": issue.number,
        "issue_status": issue.status,
        "requeued_by": current_user.username,
    }


@router.post("/{run_id}/ingest-transcript")
async def ingest_transcript(
    run_id: str,
    data: IngestTranscriptRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Backfill a run's timeline from its Claude Code transcript (nhi.4.2).

    The hooks (nhi.3) capture tool I/O + lifecycle but not the assistant's prose;
    the transcript is the authoritative full-fidelity timeline. This parses it
    (nhi.4.1) into normalized events and writes them as AgentTraceEvent rows.

    Idempotency (authoritative replace): transcript-sourced rows are tagged with
    ``payload["_source"] == "transcript"``. On re-ingest we delete all prior
    transcript-sourced rows for the run, then re-insert from the parse — so
    re-ingesting the same transcript yields the same set, never duplicates.

    Live hook-captured tool_use rows (no transcript source) are also dropped on
    ingest: the transcript reproduces those tool calls/results with higher
    fidelity, and the spec names the transcript the authoritative timeline, so we
    avoid double-listing the same tool call. Other live rows (user prompts,
    system markers) are preserved.
    """
    # Lock the run row so a concurrent live hook POST (telemetry.ingest_event) can't race
    # this rebuild to the same seq (uq_agent_trace_events_run_seq backstops it).
    run = db.query(AgentRun).filter(AgentRun.id == run_id).with_for_update().first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    # Prefer the uploaded transcript body (cloud: no shared filesystem with the
    # agent). Fall back to a server-readable path (local / shared FS dev).
    # parse_transcript() accepts either raw text or a filesystem path.
    source = data.transcript_text or data.transcript_path or run.raw_transcript_key
    if not source:
        raise HTTPException(
            status_code=400,
            detail="No transcript_text/transcript_path provided and run has no raw_transcript_key",
        )

    try:
        parsed = transcript_parser.parse_transcript(source)
    except Exception as exc:  # parser is defensive, but guard the file/IO layer
        raise HTTPException(status_code=400, detail=f"Failed to parse transcript: {exc}")

    # ── Idempotent replace: drop prior transcript-sourced rows + superseded live
    # tool_use rows so re-ingest is a clean, authoritative rebuild. ──
    prior_transcript = (
        db.query(AgentTraceEvent)
        .filter(
            AgentTraceEvent.run_id == run.id,
            AgentTraceEvent.payload["_source"].astext == TRANSCRIPT_SOURCE,
        )
        .all()
    )
    deduped = len(prior_transcript)
    for row in prior_transcript:
        db.delete(row)
    # Superseded live (hook-captured) tool_use rows — transcript is authoritative.
    live_tool_use = (
        db.query(AgentTraceEvent)
        .filter(
            AgentTraceEvent.run_id == run.id,
            AgentTraceEvent.type == "tool_use",
        )
        .all()
    )
    for row in live_tool_use:
        if row in prior_transcript:
            continue  # already deleted above
        db.delete(row)
        deduped += 1
    # Superseded live user-message rows (the human's directions, captured by the
    # UserPromptSubmit hook): the transcript reproduces them with authoritative
    # ordering + message_subtype classification, so drop the live copies to avoid
    # double-listing each direction. Other live rows (system markers) are preserved.
    live_user_msgs = (
        db.query(AgentTraceEvent)
        .filter(
            AgentTraceEvent.run_id == run.id,
            AgentTraceEvent.type == "message",
            AgentTraceEvent.role == "user",
        )
        .all()
    )
    for row in live_user_msgs:
        if row in prior_transcript:
            continue  # already deleted above (transcript-sourced)
        db.delete(row)
        deduped += 1
    db.flush()

    # Continue seq after whatever live rows we preserved.
    max_seq = (
        db.query(func.max(AgentTraceEvent.seq))
        .filter(AgentTraceEvent.run_id == run.id)
        .scalar()
    )
    next_seq = (max_seq + 1) if max_seq is not None else 0

    # First pass: insert rows, remembering transcript uuid -> row so a sidechain's
    # `parent` marker can resolve to parent_event_id once ids exist.
    uuid_to_row: dict[str, AgentTraceEvent] = {}
    pending_parents: list[tuple[AgentTraceEvent, str]] = []
    inserted: list[AgentTraceEvent] = []

    for ev in parsed:
        text = ev.get("text") or ""
        # Offload large prose to object storage, keep a truncated inline preview.
        if text and len(text) > PREVIEW_LIMIT:
            blob_key, preview = blob_store.store_with_preview(
                f"traces/{run.id}", f"{next_seq}.txt", text
            )
        else:
            blob_key = None
            preview = truncate_preview(text) if text else None

        # Structured payload, always tagged with the transcript source marker.
        payload: dict = {"_source": TRANSCRIPT_SOURCE}
        if isinstance(ev.get("payload"), dict):
            payload.update(ev["payload"])
        elif ev.get("payload") is not None:
            payload["value"] = ev["payload"]
        for k in ("model", "tool_use_id"):
            if ev.get(k) is not None:
                payload[k] = ev[k]

        tokens = ev.get("tokens")
        split = ev.get("token_split") if isinstance(ev.get("token_split"), dict) else None

        row = AgentTraceEvent(
            run_id=run.id,
            seq=next_seq,
            type=ev["type"],
            role=ev.get("role"),
            message_subtype=ev.get("message_subtype"),
            tool_name=ev.get("tool_name"),
            payload=payload,
            preview=preview,
            blob_key=blob_key,
            tokens=int(tokens) if isinstance(tokens, (int, float)) else None,
            input_tokens=int(split["input"]) if split else None,
            output_tokens=int(split["output"]) if split else None,
            cache_read_tokens=int(split["cache_read"]) if split else None,
            cache_creation_tokens=int(split["cache_creation"]) if split else None,
            is_error=bool(ev.get("is_error")),
            turn_index=ev.get("turn_index"),
        )
        db.add(row)
        inserted.append(row)
        next_seq += 1

        if ev.get("uuid"):
            uuid_to_row[ev["uuid"]] = row
        if ev.get("parent"):
            pending_parents.append((row, ev["parent"]))

    # Assign ids without committing so parent_event_id can be wired in-session.
    db.flush()

    # Second pass: resolve sidechain/subagent parent markers to parent_event_id.
    for row, parent_uuid in pending_parents:
        parent_row = uuid_to_row.get(parent_uuid)
        if parent_row is not None and parent_row.id != row.id:
            row.parent_event_id = parent_row.id

    # Backfill the run's model from the transcript when the hook never supplied one
    # (SessionStart often omits it) — so Model shows in the inspector + analytics. Set
    # before the rollups so cost resolves against the right model's prices.
    if not run.model:
        tmodel = next((ev.get("model") for ev in reversed(parsed) if ev.get("model")), None)
        if tmodel:
            run.model = tmodel

    # Recompute ALL denormalized run rollups from the freshly-reconciled events — token
    # split + total_tokens/total_cost (+ cost_is_exact), error/tool/subagent counts,
    # turns-per-run, and spec staleness (atlas #262). One aggregate query, idempotent.
    # Flush first so the aggregate sees the just-inserted rows' columns.
    db.flush()
    run_lifecycle.apply_event_rollups(db, run)

    # Forward-only decision capture: turn AskUserQuestion results (options + choice) into
    # first-class Decision rows in the same transaction. Idempotent by (source, source_ref), so
    # this rides the authoritative-replace contract above. Best-effort — a capture hiccup must
    # never fail the transcript ingest itself.
    try:
        decisions_captured = decision_capture.capture_transcript_decisions(db, run, parsed)
    except Exception:  # pragma: no cover - defensive; capture is non-critical
        logger.exception("decision capture failed for run %s", run.id)
        decisions_captured = 0

    db.commit()

    events_total = (
        db.query(AgentTraceEvent).filter(AgentTraceEvent.run_id == run.id).count()
    )
    return {
        "run_id": str(run.id),
        "events_ingested": len(inserted),
        "events_total": events_total,
        "deduped": deduped,
        "decisions_captured": decisions_captured,
    }


def _require_run_access(db: Session, run: AgentRun, current_user: User) -> None:
    """Tenant guard for by-id run reads. The caller may read a run only if it's their own
    OR it's attributable to a repo they can access (via the denormalized repository_id,
    else its bound issue). Without this, run detail / events / blobs — which can carry tool
    output, file contents and prompts — were readable cross-tenant by a guessed run id.
    Mirrors the /runs/{id}/churn guard."""
    if run.agent_user_id is not None and run.agent_user_id == current_user.id:
        return
    from .fleet import _accessible_repo_ids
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
        # 404, not 403 — don't confirm the run's existence to an unauthorized caller.
        raise HTTPException(status_code=404, detail="Run not found")


@router.get("/{run_id}")
async def get_run(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Read a run with its bead links and event count."""
    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    _require_run_access(db, run, current_user)
    return _run_summary(db, run)


@router.get("/{run_id}/decisions")
async def run_decisions(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """The decisions captured in this run — the options an agent surfaced + the choice made —
    for the run inspector's Decisions panel. Run-access-scoped (same guard as the timeline)."""
    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    _require_run_access(db, run, current_user)
    from ..schemas.decision import DecisionResponse
    rows = (
        db.query(Decision)
        .filter(Decision.run_id == run.id)
        .order_by(Decision.decided_at.asc().nullslast(), Decision.created_at.asc())
        .all()
    )
    return [DecisionResponse.model_validate(r) for r in rows]


@router.get("/{run_id}/stream")
async def stream_run(
    run_id: str,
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
    """Live SSE feed of events for a run (nhi.5).

    Subscribes to the in-process broker (``run_stream``) and relays each
    published payload as an SSE ``data:`` frame. Telemetry ingest / transcript
    backfill publish onto the same run_id, so the inspector sees tool calls,
    prose, and lifecycle markers as they happen — no polling.

    Auth note: the browser's ``EventSource`` cannot attach an ``Authorization``
    header, so this endpoint also accepts the JWT access token as a ``?token=``
    query param. A header bearer token (non-browser callers) still works via the
    optional dependency below.

    Frame types the client should expect:
      - ``{"type": "connected", "run_id": ...}`` — sent once on open.
      - any live event dict (with ``"source": "live"``) — a new timeline row.
      - ``{"type": "run_completed", ...}`` — the run closed; stop expecting more.
      - ``{"type": "reconciled", ...}`` — transcript backfill rewrote the
        canonical timeline; the client should refetch ``/events`` to replace its
        optimistic live view with the authoritative one.

    The HTTP response is opened (and the run existence checked) eagerly; the
    body is an async generator that lives for the connection. On client
    disconnect (``request.is_disconnected()`` or ``GeneratorExit``) we
    unsubscribe and clean up the queue.
    """
    # EventSource can't send Authorization headers — accept the token as a query
    # param and resolve it the same way the bearer header would be resolved.
    if current_user is None and token:
        user_id = verify_token(token, token_type="access")
        if user_id:
            current_user = db.query(User).filter(User.id == user_id).first()
    if current_user is None:
        raise HTTPException(status_code=401, detail="Authentication required")

    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    _require_run_access(db, run, current_user)
    # Don't hold the DB session open for the life of the stream.
    db.close()

    topic = str(run.id)

    async def event_generator():
        queue = run_stream.subscribe(topic)
        try:
            # Initial frame: confirms the stream is live before any event arrives.
            yield f"data: {json.dumps({'type': 'connected', 'run_id': topic})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(
                        queue.get(), timeout=STREAM_KEEPALIVE_SECS
                    )
                except asyncio.TimeoutError:
                    # Idle window — send a comment heartbeat (ignored by EventSource).
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {json.dumps(payload, default=str)}\n\n"
        finally:
            # GeneratorExit (client gone / server shutdown) lands here too.
            run_stream.unsubscribe(topic, queue)

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        # Disable proxy buffering (nginx) so frames flush immediately.
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(
        event_generator(), media_type="text/event-stream", headers=headers
    )


@router.get("/{run_id}/events")
async def get_run_events(
    run_id: str,
    limit: int = Query(1000, le=5000),
    message_subtype: Optional[str] = Query(
        None,
        description=(
            "Filter to human-message events of this subtype: kickoff | steer | "
            "interrupt. e.g. ?message_subtype=steer returns just the directions "
            "given to the agent mid-run (excludes the opening prompt)."
        ),
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Ordered event timeline for a run. parent_event_id lets the UI build the
    sub-agent tree; large payloads are fetched lazily via the /blob endpoint.

    ``message_subtype`` narrows to human ``message`` events by subtype — the clean
    way to pull the directions a human gave during the session (see
    ``agent_trace.MESSAGE_SUBTYPES``)."""
    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    _require_run_access(db, run, current_user)
    q = db.query(AgentTraceEvent).filter(AgentTraceEvent.run_id == run_id)
    if message_subtype:
        q = q.filter(AgentTraceEvent.message_subtype == message_subtype)
    events = q.order_by(AgentTraceEvent.seq).limit(limit).all()
    return {"run_id": str(run_id), "events": [_event_dict(e) for e in events], "total": len(events)}


@router.get("/{run_id}/events/{event_id}/blob")
async def get_event_blob(
    run_id: str,
    event_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Lazy-load an event's full payload from object storage (Bash stdout, file
    contents, etc.). The inline preview is on the event itself."""
    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    _require_run_access(db, run, current_user)
    event = db.query(AgentTraceEvent).filter(
        AgentTraceEvent.id == event_id,
        AgentTraceEvent.run_id == run_id,
    ).first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    if not event.blob_key:
        # No offloaded blob — the full content is the inline preview.
        return {"event_id": str(event_id), "blob_key": None, "content": event.preview or ""}
    try:
        content = blob_store.get_text(event.blob_key)
    except Exception:
        raise HTTPException(status_code=404, detail="Blob not found in object store")
    return {"event_id": str(event_id), "blob_key": event.blob_key, "content": content}


@router.get("")
async def list_runs(
    session_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    owner: Optional[str] = Query(None),
    repo: Optional[str] = Query(None),
    epic_number: Optional[int] = Query(None),
    document_id: Optional[str] = Query(None),
    limit: int = Query(50, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """List recent runs, scoped to the caller's accessible repos (tenant isolation —
    the global, unscoped list previously leaked run metadata across tenants). Optionally
    filtered by session/status and narrowed to a single owner/repo. The caller's OWN
    not-yet-linked runs are always included so 'no task' orphans still surface."""
    from .fleet import _accessible_repo_ids
    accessible = _accessible_repo_ids(db, current_user)

    target_repo_ids = set(accessible)
    if owner and repo:
        row = (
            db.query(Repository.id)
            .join(User, Repository.owner_id == User.id)
            .filter(User.username == owner, Repository.name == repo)
            .first()
        )
        rid = row[0] if row else None
        target_repo_ids = {rid} & accessible if rid is not None else set()

    q = db.query(AgentRun)
    if session_id:
        q = q.filter(AgentRun.session_id == session_id)
    if status:
        q = q.filter(AgentRun.status == status)

    # Spec-wise scope (atlas #302): narrow to an EPIC's subtree — the epic + all descendant issues,
    # matched via a run's primary issue OR a RunBead link. This is the "runs for this spec/build"
    # view (spec-writer/planner/preview runs link to the epic; code builds link to its stories).
    # Requires a resolved, accessible repo (tenant isolation preserved — issues are repo-scoped).
    if epic_number is not None:
        if not target_repo_ids:
            return {"runs": [], "total": 0}
        epic = (db.query(Issue)
                .filter(Issue.repository_id.in_(target_repo_ids), Issue.number == epic_number)
                .first())
        if epic is None:
            return {"runs": [], "total": 0}
        issue_ids = _epic_subtree_issue_ids(db, epic.id)
        bead_run_ids = db.query(RunBead.run_id).filter(RunBead.issue_id.in_(issue_ids))
        q = q.filter(or_(AgentRun.issue_id.in_(issue_ids), AgentRun.id.in_(bead_run_ids)))
        runs = q.order_by(AgentRun.started_at.desc()).limit(limit).all()
        return {"runs": [_run_summary(db, r) for r in runs], "total": len(runs)}

    # Whole-lifecycle spec scope (atlas #302): a spec's runs = runs tagged with the doc
    # (engine_input.document_id — the drafting/planning runs, which exist BEFORE any epic) UNION the
    # runs on the doc's linked issues' subtrees (the epic + its stories' code builds, once
    # /plan/create has run). Covers the pre-epic authoring window the epic-only filter misses.
    if document_id is not None:
        from ..models.document import Document
        from ..models.reference import issue_document_table
        if not target_repo_ids:
            return {"runs": [], "total": 0}
        doc = (db.query(Document)
               .filter(Document.id == document_id, Document.repository_id.in_(target_repo_ids))
               .first())
        if doc is None:
            return {"runs": [], "total": 0}
        conds = [AgentRun.engine_input["document_id"].astext == str(doc.id)]
        linked = [row[0] for row in db.query(issue_document_table.c.issue_id)
                  .filter(issue_document_table.c.document_id == doc.id).all()]
        issue_ids: set = set()
        for iid in linked:
            issue_ids.update(_epic_subtree_issue_ids(db, iid))
        if issue_ids:
            ids = list(issue_ids)
            bead_run_ids = db.query(RunBead.run_id).filter(RunBead.issue_id.in_(ids))
            conds.append(AgentRun.issue_id.in_(ids))
            conds.append(AgentRun.id.in_(bead_run_ids))
        q = q.filter(or_(*conds))
        runs = q.order_by(AgentRun.started_at.desc()).limit(limit).all()
        return {"runs": [_run_summary(db, r) for r in runs], "total": len(runs)}

    # Scope. A run belongs to a repo via its denormalized ``repository_id`` (stamped at
    # autobind even without a claimed issue) OR via a bound issue in that repo. When the
    # caller narrows to a specific repo (owner/repo given), show ONLY that repo's runs —
    # NOT the caller's other-project runs. The caller's globally-unattributed orphans
    # (no repo AND no issue) surface only in the UNfiltered list, never on a specific
    # project's page (they aren't that project's runs). Previously the orphan clause keyed
    # on issue_id alone, so every unlinked-but-repo-attributed run leaked onto every
    # project's Runs tab.
    scope_conds = []
    if target_repo_ids:
        scoped_issue_ids = db.query(Issue.id).filter(Issue.repository_id.in_(target_repo_ids))
        scope_conds.append(AgentRun.repository_id.in_(target_repo_ids))
        scope_conds.append(AgentRun.issue_id.in_(scoped_issue_ids))
    if not (owner and repo):
        scope_conds.append(and_(AgentRun.repository_id.is_(None),
                                AgentRun.issue_id.is_(None),
                                AgentRun.agent_user_id == current_user.id))
    if not scope_conds:
        return {"runs": [], "total": 0}
    q = q.filter(or_(*scope_conds))

    runs = q.order_by(AgentRun.started_at.desc()).limit(limit).all()
    return {"runs": [_run_summary(db, r) for r in runs], "total": len(runs)}
