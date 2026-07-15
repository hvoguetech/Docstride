"""Agent telemetry ingest (nhi.3) — receives Claude Code hook events and writes
the run + tool-call timeline to Postgres (large payloads offloaded to MinIO).

The Claude Code capture hooks (.claude/hooks/telemetry.sh) POST the raw hook JSON
here. Events are correlated to a run by session_id (open_run is idempotent), so a
session that claimed an issue via /agent/claim-issue lands its tool calls on the
same AgentRun.

Honest scope note (from the F3 spec): hooks carry tool I/O + lifecycle, not the
assistant's prose. Full-fidelity prose/thinking comes from transcript ingestion
(nhi.4), triggered off the transcript_path captured here on Stop / SessionEnd.
"""

import json
import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..middleware.auth import get_current_user_or_api_key
from ..models.user import User
from ..models.agent_trace import AgentRun, AgentTraceEvent
from ..services import run_lifecycle
from ..services import run_stream
from ..services import transcript_parser
from ..services.object_store import blob_store, truncate_preview, PREVIEW_LIMIT

logger = logging.getLogger(__name__)

router = APIRouter()


class HookEvent(BaseModel):
    """Mirror of the Claude Code hook stdin payload. Extra fields are tolerated."""
    session_id: str
    hook_event_name: str
    cwd: Optional[str] = None
    source: Optional[str] = None          # SessionStart
    reason: Optional[str] = None          # SessionEnd
    transcript_path: Optional[str] = None  # Stop / SessionEnd (local/shared-FS path)
    transcript_text: Optional[str] = None  # Stop / SessionEnd (uploaded body — cloud)
    tool_name: Optional[str] = None
    tool_input: Optional[Any] = None
    tool_result: Optional[Any] = None     # PostToolUse (newer field name)
    tool_response: Optional[Any] = None   # PostToolUse (older field name)
    prompt: Optional[str] = None          # UserPromptSubmit
    # optional run metadata the wrapper may enrich with
    model: Optional[str] = None
    git_branch: Optional[str] = None
    git_commit: Optional[str] = None
    agent_name: Optional[str] = None
    # optional task correlation the session/hook self-reports, so a run links to its
    # task at ingest (no longer dependent on a separate /agent/claim-issue call).
    owner: Optional[str] = None
    repo: Optional[str] = None
    issue_number: Optional[int] = None
    bead_ref: Optional[str] = None

    class Config:
        extra = "allow"


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=str)
    except Exception:
        return str(value)


def _result_text(ev: HookEvent) -> str:
    """Extract the tool's output text from whichever result field is present."""
    res = ev.tool_result if ev.tool_result is not None else ev.tool_response
    if res is None:
        return ""
    if isinstance(res, dict):
        # common shapes: {"output": "...", "exit_code": 0} or {"stdout": "..."}
        for k in ("output", "stdout", "content", "result"):
            if k in res and res[k] is not None:
                return _as_text(res[k])
        return _as_text(res)
    return _as_text(res)


def _is_error(ev: HookEvent) -> bool:
    if ev.hook_event_name.endswith("Failure"):
        return True
    res = ev.tool_result if ev.tool_result is not None else ev.tool_response
    if isinstance(res, dict):
        ec = res.get("exit_code")
        if ec is not None and ec != 0:
            return True
        if res.get("error") or res.get("is_error"):
            return True
    return False


def _offload(run_id, seq: int, text: str):
    """Return (blob_key, preview): large text → MinIO + truncated preview; small → inline."""
    if text and len(text) > PREVIEW_LIMIT:
        key, preview = blob_store.store_with_preview(
            f"traces/{run_id}", f"{seq}.txt", text
        )
        return key, preview
    return None, (truncate_preview(text) if text else None)


def _next_seq(db: Session, run_id) -> int:
    """Next monotonic seq for a run = max(seq) + 1.

    NOT count(): ingest_transcript deletes superseded rows, so a count under-reports
    after a delete and would reuse a seq that still exists (collision). Callers hold a
    FOR UPDATE lock on the run row so concurrent hook POSTs allocate distinct seqs;
    uq_agent_trace_events_run_seq is the hard backstop.
    """
    max_seq = (
        db.query(func.max(AgentTraceEvent.seq))
        .filter(AgentTraceEvent.run_id == run_id)
        .scalar()
    )
    return (max_seq + 1) if max_seq is not None else 0


def _publish_live(run_id, row: AgentTraceEvent, repo_id=None) -> None:
    """Fan a freshly-committed event out to live SSE subscribers (nhi.5).

    Best-effort: a publish failure must never fail telemetry ingest, since the
    row is already durably in Postgres. Reuses runs._event_dict so the live
    frame shape matches the canonical /events payload, and tags source:'live'
    so the inspector can mark it optimistic until transcript reconciliation.
    ``repo_id`` scopes the fleet-mirror copy to the owning tenant (7i5.8).
    """
    try:
        from .runs import _event_dict
        run_stream.publish(str(run_id), {**_event_dict(row), "source": "live"}, repo_id=repo_id)
    except Exception:  # pragma: no cover - streaming is non-critical to ingest
        logger.debug("run_stream publish skipped for run %s", run_id)


@router.post("/event")
async def ingest_event(
    ev: HookEvent,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_api_key),
):
    """Single ingest endpoint for all hook events, dispatched by hook_event_name."""
    name = ev.hook_event_name

    # ── Session lifecycle ──
    if name == "SessionStart":
        run = run_lifecycle.open_run(
            db, session_id=ev.session_id, agent_user_id=current_user.id,
            agent_name=ev.agent_name or current_user.username,
            model=ev.model, git_branch=ev.git_branch, git_commit=ev.git_commit, cwd=ev.cwd,
        )
        run_lifecycle.autobind(
            db, run, owner=ev.owner, repo=ev.repo,
            issue_number=ev.issue_number, bead_ref=ev.bead_ref,
        )
        db.commit()
        # Tell the live fleet view a run opened (nhi.12). Best-effort, post-commit.
        try:
            run_stream.publish_fleet(
                {"type": "run_opened", "run_id": str(run.id), "agent_name": run.agent_name},
                repo_id=run_lifecycle.repo_id_for_run(db, run),
            )
        except Exception:  # pragma: no cover - streaming is non-critical
            logger.debug("run_opened publish skipped for run %s", run.id)
        return {"run_id": str(run.id), "status": run.status}

    if name == "SessionEnd":
        runs = run_lifecycle.close_by_session(db, ev.session_id, status="completed")
        # Capture the transcript pointer for nhi.4 backfill.
        if ev.transcript_path:
            for run in runs:
                run.raw_transcript_key = ev.transcript_path
        db.commit()

        # Auto-trigger full-fidelity backfill from the transcript (nhi.3 -> nhi.4)
        # BEFORE announcing the run is done, so the canonical (reconciled) timeline
        # is committed first. Best-effort: a parse/IO failure must never fail the
        # session-close. Works when the API shares a filesystem with the agent
        # (local/dev); a hosted setup uploads the transcript body instead of a path.
        ingested = 0
        if ev.transcript_text or ev.transcript_path:
            from .runs import ingest_transcript, IngestTranscriptRequest
            for run in runs:
                try:
                    await ingest_transcript(
                        str(run.id),
                        IngestTranscriptRequest(
                            transcript_text=ev.transcript_text,
                            transcript_path=ev.transcript_path,
                        ),
                        db, current_user,
                    )
                    ingested += 1
                    # Transcript backfill rewrote the canonical timeline — signal
                    # clients to refetch /events and drop optimistic live rows.
                    try:
                        run_stream.publish(
                            str(run.id),
                            {"type": "reconciled", "run_id": str(run.id)},
                            repo_id=run_lifecycle.repo_id_for_run(db, run),
                        )
                    except Exception:  # pragma: no cover
                        logger.debug("reconciled publish skipped for run %s", run.id)
                except Exception as e:  # pragma: no cover - backfill is non-critical
                    logger.debug("auto transcript ingest skipped for run %s: %s", run.id, e)

        # Terminal frame LAST — published only after the canonical timeline is
        # committed — so the client's close-on-run_completed refetch sees the
        # reconciled (transcript) timeline, never stale optimistic live rows that the
        # backfill already replaced (nhi.5 staleness-race fix). Best-effort.
        for run in runs:
            try:
                run_stream.publish(
                    str(run.id),
                    {"type": "run_completed", "run_id": str(run.id), "status": run.status},
                    repo_id=run_lifecycle.repo_id_for_run(db, run),
                )
            except Exception:  # pragma: no cover - streaming is non-critical
                logger.debug("run_completed publish skipped for run %s", run.id)

        return {"closed": len(runs), "run_ids": [str(r.id) for r in runs], "ingested": ingested}

    # ── Everything else attaches to the session's run (open if needed) ──
    run = run_lifecycle.open_run(
        db, session_id=ev.session_id, agent_user_id=current_user.id,
        agent_name=ev.agent_name or current_user.username,
    )

    # Auto-link the run to a task if it isn't bound yet: explicit refs the hook may
    # carry, or a bead id parsed from a `bd ... --claim` Bash command. Idempotent.
    _bash_cmd = ev.tool_input.get("command") if (
        ev.tool_name == "Bash" and isinstance(ev.tool_input, dict)
    ) else None
    run_lifecycle.autobind(
        db, run, owner=ev.owner, repo=ev.repo,
        issue_number=ev.issue_number, bead_ref=ev.bead_ref, bash_command=_bash_cmd,
    )

    # Stop / SubagentStop: the assistant just finished a response and the hook uploads
    # the transcript body here. INGEST IT NOW — don't wait for SessionEnd, which almost
    # never fires (abandoned sessions go stale), leaving tokens/turns/model/cost forever
    # NULL. The run stays running; the next Stop re-ingests idempotently (transcript
    # ingest is an authoritative replace).
    if name in ("Stop", "SubagentStop"):
        if ev.transcript_path:
            run.raw_transcript_key = ev.transcript_path
        run_lifecycle.touch_run(db, run)  # a Stop means the agent is alive
        db.commit()
        ingested = False
        if ev.transcript_text or ev.transcript_path:
            from .runs import ingest_transcript, IngestTranscriptRequest
            try:
                await ingest_transcript(
                    str(run.id),
                    IngestTranscriptRequest(
                        transcript_text=ev.transcript_text,
                        transcript_path=ev.transcript_path,
                    ),
                    db, current_user,
                )
                ingested = True
                try:
                    run_stream.publish(
                        str(run.id),
                        {"type": "reconciled", "run_id": str(run.id)},
                        repo_id=run_lifecycle.repo_id_for_run(db, run),
                    )
                except Exception:  # pragma: no cover - streaming is non-critical
                    logger.debug("reconciled publish skipped for run %s", run.id)
            except Exception as e:  # pragma: no cover - ingest is best-effort at Stop
                logger.debug("stop-time transcript ingest skipped for run %s: %s", run.id, e)
        return {"run_id": str(run.id), "recorded": "transcript", "ingested": ingested}

    # Skip PreToolUse for the timeline — PostToolUse carries input + result.
    if name == "PreToolUse":
        db.commit()
        return {"run_id": str(run.id), "skipped": "pre_tool_use"}

    # Serialize seq allocation for this run: lock the run row so concurrent hook POSTs
    # (parallel tool calls / retries) and a concurrent transcript ingest can't race to
    # the same seq. uq_agent_trace_events_run_seq is the hard backstop if they do.
    db.query(AgentRun).filter(AgentRun.id == run.id).with_for_update().first()
    seq = _next_seq(db, run.id)

    if ev.tool_name:
        # Tool-call event: input in payload (queryable), result offloaded to MinIO.
        blob_key, preview = _offload(run.id, seq, _result_text(ev))
        payload = ev.tool_input if isinstance(ev.tool_input, dict) else (
            {"value": ev.tool_input} if ev.tool_input is not None else None
        )
        row = AgentTraceEvent(
            run_id=run.id, seq=seq, type="tool_use", role="tool",
            tool_name=ev.tool_name, payload=payload, preview=preview,
            blob_key=blob_key, is_error=_is_error(ev),
        )
    elif name == "UserPromptSubmit":
        prompt = ev.prompt or ""
        blob_key, preview = _offload(run.id, seq, prompt)
        # Sub-classify the direction: the run's first human prompt is the kickoff,
        # later ones are steers, ESC interrupts are interrupt. `has_prior` runs under
        # the run-row FOR UPDATE lock held above, so it can't miss a concurrent prompt.
        has_prior = (
            db.query(AgentTraceEvent.id)
            .filter(
                AgentTraceEvent.run_id == run.id,
                AgentTraceEvent.type == "message",
                AgentTraceEvent.role == "user",
            )
            .first()
            is not None
        )
        subtype = transcript_parser.classify_user_message(prompt, is_first=not has_prior)
        row = AgentTraceEvent(
            run_id=run.id, seq=seq, type="message", role="user",
            message_subtype=subtype, preview=preview, blob_key=blob_key,
        )
    else:
        # Unknown/auxiliary event — record a lightweight marker so the timeline is complete.
        row = AgentTraceEvent(
            run_id=run.id, seq=seq, type="message", role="system",
            preview=truncate_preview(name),
        )

    db.add(row)
    # Liveness: an event means the agent is alive — bump last_seen so the reaper
    # doesn't mark it stale even if it never calls /heartbeat explicitly.
    run_lifecycle.touch_run(db, run)
    db.commit()
    db.refresh(row)
    # Push to any live SSE subscribers (nhi.5). Best-effort, post-commit.
    _publish_live(run.id, row, repo_id=run_lifecycle.repo_id_for_run(db, run))
    return {"run_id": str(run.id), "event_id": str(row.id), "seq": seq, "is_error": row.is_error}
