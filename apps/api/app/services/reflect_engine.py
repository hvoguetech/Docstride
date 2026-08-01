"""ReflectionEngine — distill a finished run's trace into reusable knowledge (atlas #259/#519).

Reflection memory: after a task-bearing run closes, this engine reads that run's trace (outcome,
errors, tool calls, churn) and asks the model to distil it into durable, transferable knowledge.

Two artifacts come out of the SAME model call:
  - a structured **Engineering Memory Record** (Task/Root Cause/Files/Decision/Tradeoffs/Tests/
    Components) → a governed ``Document(context_type=decision)`` (atlas #519/#520), written only
    when ``ENGINEERING_MEMORY_ENABLED``; and
  - N atomic typed **units** → ``RunLesson`` rows in status ``proposed`` — agent-DRAFTED and
    advisory, they do NOT reach future runs until a HUMAN promotes them (draft-vs-release split).
The record + unit persistence lives in ``services/engineering_memory``; this engine owns the LLM
call, the streaming, and the parse. A legacy bare-list model output still writes units only.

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
    "the run's trace you distil DURABLE ENGINEERING KNOWLEDGE that would make the next task go "
    "better — a structured record of what was done plus a few concrete, transferable takeaways "
    "(\"when using X, configure Y first\", \"this error means Z\"), never task-specific trivia. "
    "Base every field ONLY on evidence in the trace; leave a field null/empty rather than guess. "
    "If nothing is genuinely reusable, return an empty units list. Output STRICT JSON only."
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


def _issue_ref(db: Session, source: AgentRun):
    """A stable human ref for the source run's issue ('#123'), used to title the record so
    re-extraction of the same task supersedes rather than duplicates. None when unbound."""
    if not source.issue_id:
        return None
    try:
        from ..models.issue import Issue
        row = db.query(Issue.number).filter(Issue.id == source.issue_id).first()
        return f"#{row[0]}" if row and row[0] is not None else None
    except Exception:  # pragma: no cover - titling aid only
        return None


class ReflectionEngine(run_engine.RunEngine):
    runtime = "reflect"

    def execute(self, db: Session, run: AgentRun) -> run_engine.RunOutcome:
        from ..core.config import settings
        from ..models.repository import Repository
        from . import run_lifecycle, run_stream, ai_stage_resolver, engineering_memory as em, run_files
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

        # Diff-grounding (atlas #527): feed the ACTUAL code changes so root_cause/decision are
        # grounded in the diff, not just tool-call breadcrumbs. Empty when the run edited nothing.
        change_digest = run_files.build_change_digest(db, source)
        changes_block = (f"Code changes made in this run:\n\"\"\"\n{change_digest}\n\"\"\"\n"
                         if change_digest else "")
        user = (
            f"Task run digest:\n\"\"\"\n{_trace_digest(db, source)}\n\"\"\"\n"
            f"{changes_block}"
            f"Project stack: {stack or 'unspecified'}.\n\n"
            "Return STRICT JSON, an object:\n"
            '{"record": {"task": str, "outcome": "success|partial|failed",'
            ' "root_cause": str|null, "decision": str|null, "tradeoffs": str|null,'
            ' "files_changed": [str], "regression_tests": [str], "related_components": [str]},\n'
            ' "units": [{"unit_type": "decision|root_cause|pattern|gotcha|lesson|component_note",'
            ' "statement": str, "trigger": str|null,'
            ' "scope_kind": "repo|stack|framework", "scope_value": str|null, "components": [str]}]}\n'
            "record.task is a one-line summary of what was attempted. units are the durable, "
            "transferable takeaways (max 6) — use scope_kind \"stack\" (scope_value = the stack) "
            "for stack-specific ones, \"repo\" otherwise. Empty units [] if nothing is reusable. "
            "JSON only."
        )
        raw = stream_llm(SYSTEM, user, model=params.get("model") or run.model or creds.model,
                         api_key=creds.api_key, on_delta=on_delta)

        thinking = "".join(thinking_buf).strip()
        if thinking:
            writer.write(type="thinking", role="assistant", preview=thinking[:_PREVIEW_MAX])

        # Parse both shapes: the structured object {"record":{...},"units":[...]} (or a flat record
        # carrying "units"), and the legacy bare list of lesson dicts (units only, no record).
        parsed = _extract_json(raw or "")
        record = None
        if isinstance(parsed, list):
            record = em.EngineeringMemoryRecord(
                units=[u for u in (em.normalize_unit(x) for x in parsed) if u])
        elif isinstance(parsed, dict):
            inner = parsed.get("record") if isinstance(parsed.get("record"), dict) else parsed
            merged = dict(inner)
            if isinstance(parsed.get("units"), list) and "units" not in merged:
                merged["units"] = parsed["units"]
            record = em.normalize_record(merged)

        document = None
        units_written = 0
        if record is not None:
            # The record Document is opt-in (spends tokens + creates a governed artifact); the
            # atomic proposed units always land (that is the legacy reflection behavior).
            if settings.ENGINEERING_MEMORY_ENABLED and record.task:
                document = em.write_record(db, source, repository, record,
                                           issue_ref=_issue_ref(db, source))
            units_written = em.write_units(db, source, record, document=document, stack=stack)

        rec_note = " + engineering-memory record" if document is not None else ""
        summary = (f"Proposed {units_written} unit{'' if units_written == 1 else 's'}{rec_note} "
                   f"from run {source_run_id}."
                   if (units_written or document is not None) else "No reusable knowledge found.")
        writer.write(type="message", role="assistant", preview=summary)
        return run_engine.RunOutcome(
            status="completed", outcome=summary,
            detail={"lessons_proposed": units_written,
                    "record_document_id": str(document.id) if document is not None else None})


register = run_engine.register(ReflectionEngine())
