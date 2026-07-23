"""ReflectionEngine — distill a finished run's trace into reusable lessons (atlas #259).

Reflection memory: after a task-bearing run closes, this engine reads that run's trace (outcome,
errors, tool calls, churn) and asks the model for 1–3 concise, reusable lessons —
"when using X, do Y first." Lessons are written as ``RunLesson`` rows in status ``proposed``:
agent-DRAFTED and advisory, they do NOT reach future runs until a HUMAN promotes them (the
draft-vs-release accountability split). Streamed into the run timeline like the other engines.

Registered on the RunEngine port under ``reflect``; self-registers via ``run_engine.register`` so
it needs no edit to run_engine.py, and is imported by both the API (reflection router) and the
worker (tasks.agent_tasks) so it resolves wherever a run runs.
"""

from __future__ import annotations

import json
import logging
import re

from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun, AgentTraceEvent
from . import run_engine

logger = logging.getLogger(__name__)

_PREVIEW_MAX = 2000
_MAX_TRACE_EVENTS = 120           # cap the trace slice we feed the model
_FENCE_RE = re.compile(r"```(?:json)?\s*\n(.*?)\n```", re.DOTALL)

SYSTEM = (
    "You are a senior engineer running a blameless retrospective on an AI coding/spec run. From "
    "the run's trace you extract at most THREE concrete, reusable lessons that would make the "
    "NEXT run on this kind of task go better — the durable, transferable kind (\"when using X, "
    "configure Y first\", \"this error means Z\"), never task-specific trivia. If there is nothing "
    "genuinely reusable, return an empty list. Output STRICT JSON only."
)


def _extract_json(raw: str):
    if not raw:
        return None
    m = _FENCE_RE.search(raw)
    candidate = (m.group(1) if m else raw).strip()
    if not candidate.startswith("[") and not candidate.startswith("{"):
        s = candidate.find("[")
        e = candidate.rfind("]")
        if s == -1 or e == -1 or e <= s:
            return None
        candidate = candidate[s : e + 1]
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        return None


def _trace_digest(db: Session, run: AgentRun) -> str:
    """A compact, model-friendly view of the source run: outcome + the salient steps."""
    lines = [
        f"Run status: {run.status}",
        f"Outcome: {(run.outcome or '')[:1000]}",
        f"Errors: {run.error_count or 0}, tool calls: {run.tool_call_count or 0}, turns: {run.turn_count or 0}",
    ]
    if run.spec_stale_at_close:
        lines.append("Note: the spec changed under this run (spec_stale_at_close).")
    events = (
        db.query(AgentTraceEvent)
        .filter(AgentTraceEvent.run_id == run.id)
        .order_by(AgentTraceEvent.seq)
        .limit(_MAX_TRACE_EVENTS)
        .all()
    )
    for e in events:
        if e.type == "tool_use":
            lines.append(f"- tool {e.tool_name}: {(e.preview or '')[:200]}")
        elif e.is_error:
            lines.append(f"- ERROR ({e.error_type or 'error'}): {(e.preview or '')[:300]}")
        elif e.type in ("message", "thinking") and e.preview:
            lines.append(f"- {e.role or 'assistant'}: {(e.preview or '')[:200]}")
    return "\n".join(lines)


class ReflectionEngine(run_engine.RunEngine):
    runtime = "reflect"

    def execute(self, db: Session, run: AgentRun) -> run_engine.RunOutcome:
        from ..models.repository import Repository
        from ..models.run_lesson import RunLesson
        from . import run_lifecycle, run_stream, ai_stage_resolver
        from .coding_agent_runner import RunEventWriter
        from .llm import stream_llm

        params = run.engine_input or {}
        source_run_id = params.get("source_run_id")
        source = db.query(AgentRun).filter(AgentRun.id == source_run_id).first() if source_run_id else None
        if source is None:
            return run_engine.RunOutcome(status="failed",
                                         outcome="reflect run has no resolvable source_run_id")

        repository = None
        if source.repository_id:
            repository = db.query(Repository).filter(Repository.id == source.repository_id).first()
        creds = ai_stage_resolver.effective_creds_for_repository(db, repository, "reflect")

        try:
            repo_id = run_lifecycle.repo_id_for_run(db, run)
        except Exception:
            repo_id = None
        writer = RunEventWriter(db, run, repo_id=repo_id)
        writer.record_kickoff(f"Reflect on run {source_run_id}")

        if not creds.api_key:
            return run_engine.RunOutcome(status="failed",
                                         outcome="reflection isn't configured for this workspace (no Anthropic key)")

        stack = getattr(repository, "project_type", None)
        thinking_buf: list[str] = []

        def on_delta(kind: str, text: str) -> None:
            if kind == "thinking":
                thinking_buf.append(text)
            try:
                run_stream.publish(str(run.id),
                                   {"type": f"{kind}_delta", "run_id": str(run.id), "text": text},
                                   repo_id=repo_id)
            except Exception:
                pass

        user = (
            f"Task run digest:\n\"\"\"\n{_trace_digest(db, source)}\n\"\"\"\n"
            f"Project stack: {stack or 'unspecified'}.\n\n"
            "Return JSON: a list (max 3) of "
            '{"lesson": str, "trigger": str, "scope_kind": "repo|stack|framework", "scope_value": str}. '
            "Use scope_kind \"stack\" (scope_value = the stack) for stack-specific lessons, \"repo\" for "
            "repo-wide ones. Empty list [] if nothing is genuinely reusable. JSON only."
        )
        raw = stream_llm(SYSTEM, user, model=params.get("model") or run.model or creds.model,
                         api_key=creds.api_key, on_delta=on_delta)

        thinking = "".join(thinking_buf).strip()
        if thinking:
            writer.write(type="thinking", role="assistant", preview=thinking[:_PREVIEW_MAX])

        parsed = _extract_json(raw or "")
        lessons = parsed if isinstance(parsed, list) else []
        written = 0
        for item in lessons:
            if not isinstance(item, dict):
                continue
            text = (item.get("lesson") or "").strip()
            if not text:
                continue
            scope_kind = (item.get("scope_kind") or "repo").strip()
            if scope_kind not in ("repo", "stack", "framework"):
                scope_kind = "repo"
            scope_value = (item.get("scope_value") or "").strip() or (stack if scope_kind == "stack" else None)
            db.add(RunLesson(
                repository_id=source.repository_id,
                workspace_id=source.workspace_id,
                source_run_id=source.id,
                issue_id=source.issue_id,
                lesson=text,
                trigger=(item.get("trigger") or "").strip() or None,
                scope_kind=scope_kind,
                scope_value=scope_value,
                status="proposed",
                evidence={"source_run_id": str(source.id), "outcome": (source.outcome or "")[:500]},
            ))
            written += 1

        summary = (f"Proposed {written} lesson{'' if written == 1 else 's'} from run {source_run_id}."
                   if written else "No reusable lessons found.")
        writer.write(type="message", role="assistant", preview=summary)
        return run_engine.RunOutcome(status="completed", outcome=summary,
                                     detail={"lessons_proposed": written})


register = run_engine.register(ReflectionEngine())
