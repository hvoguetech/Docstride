"""Stream a CodingAgent's execution into the run timeline (live SSE + persisted trace).

Bridges ``app.agent`` (the in-process tool loop) to the platform's run infrastructure.
Each agent event becomes an ``AgentTraceEvent`` row *and* a live ``run_stream`` frame, so
the run inspector (``GET /api/v1/runs/{id}/stream``) shows tool calls and prose as they
happen — exactly like the CLI agents the hooks already trace.

Why this needs no frontend changes: agent events reuse the platform's own EVENT_TYPES
(``message`` / ``tool_use`` / ``tool_result`` / ``error``) and the same frame shape as
hook-captured telemetry (see ``app.api.runs._event_dict``). The run page renders them as
ordinary timeline rows; persisting the rows means they also survive the ``/events``
refetch that fires on ``run_completed`` (a live-only frame would vanish).

``map_agent_event`` is kept a pure function (no DB) so the mapping is unit-testable
without Postgres; ``RunEventWriter`` adds persistence + fan-out.
"""

from __future__ import annotations

import logging
import os
from typing import List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..agent import AgentConfig, AgentResult, CodingAgent, ToolCall
from ..core.config import settings
from ..models.agent_trace import AgentRun, AgentTraceEvent
from ..models.repository import Repository
from . import run_lifecycle, run_stream, ai_stage_resolver

logger = logging.getLogger(__name__)

# Inline preview cap. The full tool output already lives on the AgentTraceEvent (payload);
# preview is the truncated body the timeline shows without opening a blob.
_PREVIEW_MAX = 2000


def resolve_repo_workdir(owner: str, repo: str) -> Optional[str]:
    """Map an (owner, repo) to a local checkout directory under
    ``settings.CODING_AGENT_WORKSPACE_ROOT`` — tries ``<root>/<owner>/<repo>`` then
    ``<root>/<repo>``. Returns None when the root is unset or no checkout exists, so the
    caller refuses to launch (server-controlled path; on-demand cloning is a later step)."""
    root = settings.CODING_AGENT_WORKSPACE_ROOT
    if not root:
        return None
    for candidate in (os.path.join(root, owner, repo), os.path.join(root, repo)):
        if os.path.isdir(candidate):
            return candidate
    return None


def _preview(text: Optional[str]) -> Optional[str]:
    if text is None:
        return None
    text = str(text)
    if len(text) <= _PREVIEW_MAX:
        return text
    return text[:_PREVIEW_MAX] + f"\n… [+{len(text) - _PREVIEW_MAX} chars]"


def _tool_use_summary(inp: dict) -> str:
    """A compact one-line view of a tool call's args for the tool_use preview."""
    if not isinstance(inp, dict):
        return str(inp)
    for key in ("path", "command", "pattern"):
        if key in inp:
            return f"{key}={inp[key]}"
    return ", ".join(f"{k}={v}" for k, v in inp.items())


def map_agent_event(kind: str, payload: object) -> List[dict]:
    """Pure map: one agent ``on_event`` → the AgentTraceEvent field-dicts it produces.

    - ``text``   → an assistant ``message`` row (interim reasoning or the final answer).
    - ``tool``   → a ``tool_use`` row (the call) + a ``tool_result`` row (the output),
                   matching the platform's split into two EVENT_TYPES.
    - ``result`` → nothing here; the final summary is recorded as the run outcome by the
                   caller (recording it as a row would duplicate the final ``text`` event).
    """
    if kind == "text":
        text = str(payload or "").strip()
        if not text:
            return []
        return [{"type": "message", "role": "assistant", "preview": _preview(text)}]
    if kind == "tool":
        call: ToolCall = payload  # type: ignore[assignment]
        return [
            {"type": "tool_use", "role": "assistant", "tool_name": call.name,
             "payload": call.input, "preview": _preview(_tool_use_summary(call.input))},
            {"type": "tool_result", "role": "tool", "tool_name": call.name,
             "preview": _preview(call.output), "is_error": call.is_error},
        ]
    return []


class RunEventWriter:
    """Persists each mapped agent event as an ``AgentTraceEvent`` and fans a live frame out
    to the run's SSE subscribers. Seq is allocated locally (the writer owns the run for the
    duration of the agent loop, so there is no concurrent seq writer)."""

    def __init__(self, db: Session, run: AgentRun, *, repo_id=None) -> None:
        self.db = db
        self.run = run
        self.run_id = str(run.id)
        self.repo_id = repo_id
        max_seq = (
            db.query(func.max(AgentTraceEvent.seq))
            .filter(AgentTraceEvent.run_id == run.id)
            .scalar()
        )
        self._seq = (max_seq + 1) if max_seq is not None else 0

    def write(self, **fields) -> AgentTraceEvent:
        row = AgentTraceEvent(run_id=self.run.id, seq=self._seq, started_at=func.now(), **fields)
        self._seq += 1
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        try:
            run_stream.publish(self.run_id, _event_frame(row), repo_id=self.repo_id)
        except Exception:  # streaming is best-effort; the persisted row is the source of truth
            logger.debug("run_stream publish failed for run %s", self.run_id, exc_info=True)
        return row

    def record_kickoff(self, prompt: str) -> None:
        self.write(type="message", role="user", message_subtype="kickoff", preview=_preview(prompt))

    def on_event(self, kind: str, payload: object) -> None:
        for fields in map_agent_event(kind, payload):
            self.write(**fields)


def _event_frame(e: AgentTraceEvent) -> dict:
    """Live SSE frame for a trace row — mirrors ``app.api.runs._event_dict`` (kept local to
    avoid a service→api import) plus the ``source: "live"`` tag the client keys on."""
    return {
        "id": str(e.id),
        "seq": e.seq,
        "type": e.type,
        "role": e.role,
        "message_subtype": e.message_subtype,
        "tool_name": e.tool_name,
        "payload": e.payload,
        "preview": e.preview,
        "has_blob": bool(e.blob_key),
        "is_error": e.is_error,
        "started_at": str(e.started_at) if e.started_at else None,
        "created_at": str(e.created_at) if e.created_at else None,
        "source": "live",
    }


def _publish_completed(run: AgentRun, repo_id) -> None:
    try:
        run_stream.publish(
            str(run.id),
            {"type": "run_completed", "run_id": str(run.id), "status": run.status},
            repo_id=repo_id,
        )
    except Exception:  # pragma: no cover - streaming is non-critical
        logger.debug("run_completed publish failed for run %s", run.id, exc_info=True)


def stream_run(
    db: Session,
    *,
    run: AgentRun,
    prompt: str,
    config: Optional[AgentConfig] = None,
    repo_id=None,
    close: bool = True,
) -> AgentResult:
    """Run the coding agent against ``run``, streaming every step to the run timeline.

    Records a kickoff row, then one row per agent event, then (when ``close``) closes the
    run and emits the ``run_completed`` control frame. On agent failure, records an error
    row, fails the run, and re-raises.
    """
    if repo_id is None:
        try:
            repo_id = run_lifecycle.repo_id_for_run(db, run)
        except Exception:
            repo_id = None

    writer = RunEventWriter(db, run, repo_id=repo_id)
    writer.record_kickoff(prompt)
    # Resolve the coding_agent-stage key for this run's workspace (via repo). Falls back to
    # the platform key during the transition (epic #356); leaves cfg.api_key set otherwise.
    cfg = config or AgentConfig()
    if repo_id is not None and not cfg.api_key:
        _repo = db.query(Repository).filter(Repository.id == repo_id).first()
        _cc = ai_stage_resolver.effective_creds(db, (_repo.workspace_id if _repo else None), "coding_agent")
        if _cc.available:
            cfg.api_key = _cc.api_key
    agent = CodingAgent(cfg)

    try:
        result = agent.run(prompt, on_event=writer.on_event)
    except Exception as e:
        writer.write(type="error", role="system", is_error=True,
                     preview=_preview(f"agent error: {e}"))
        if close:
            run_lifecycle.close_run(db, run, status="failed", outcome=f"agent error: {e}"[:2000])
            db.commit()
            _publish_completed(run, repo_id)
        raise

    if close:
        run_lifecycle.close_run(db, run, status="completed", outcome=(result.text or "")[:2000])
        db.commit()
        _publish_completed(run, repo_id)
    return result


def open_and_stream(
    db: Session,
    *,
    prompt: str,
    workdir: str,
    agent_user_id=None,
    agent_name: str = "coding-agent",
    session_id: Optional[str] = None,
    owner: Optional[str] = None,
    repo: Optional[str] = None,
    issue_number: Optional[int] = None,
    config: Optional[AgentConfig] = None,
) -> tuple[AgentRun, AgentResult]:
    """Open (or adopt) a run for this session, bind it to a task if owner/repo given, then
    stream the agent. Returns ``(run, result)``."""
    cfg = config or AgentConfig(workdir=workdir)
    if cfg.workdir in (None, "", "."):
        cfg.workdir = workdir
    run = run_lifecycle.open_run(
        db,
        session_id=session_id,
        agent_user_id=agent_user_id,
        agent_name=agent_name,
        model=cfg.model or settings.CODING_AGENT_MODEL,
        cwd=workdir,
    )
    if owner and repo:
        run_lifecycle.autobind(db, run, owner=owner, repo=repo, issue_number=issue_number)
    db.commit()
    db.refresh(run)
    result = stream_run(db, run=run, prompt=prompt, config=cfg)
    return run, result
