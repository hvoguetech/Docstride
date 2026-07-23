"""RunEngine port — the pluggable runtime that executes one AgentRun (atlas #259, M1).

The Agents control plane keeps *config* (agent_definitions + effective config) separate from
*execution*. This module is the execution port: a small ABC every runtime implements, keyed by
a ``runtime`` string, plus a registry so a dispatched run resolves to its engine by
``AgentRun.runtime`` alone.

Adapters:
- ``CodingAgentEngine`` (``coding_agent``) — wraps ``coding_agent_runner`` (today's /agent path,
  the one real long-lived background run); behaviour-identical to the pre-port call.
- ``SpecAgentEngine`` (``spec_agent``) — wraps today's in-process spec assistant
  (``services.spec_agent``); behaviour-identical to calling ``spec_agent.chat`` directly.
- ``SpecPlannerEngine`` (``spec_planner``) — wraps ``services.spec_planner`` (spec → epic +
  INVEST stories). Unlike the sync ``/plan`` endpoint, it streams the model's reasoning + the
  proposed plan into the run timeline (live SSE + a persisted thinking row and plan row), so a
  caller can watch the planner think. Propose-only — creates no issues.
- ``LangGraphEngine`` (``langgraph``) — lands later (design 31888b75); until then
  ``resolve_engine('langgraph')`` raises a clear "not available yet".

Contract: an engine reads everything it needs from ``run.engine_input`` (persisted at launch) so
the worker rehydrates the whole run from ``run_id`` — no state travels in the task payload. An
engine MUST NOT open the run (the launcher did) and SHOULD NOT worry about the final close: the
engine-agnostic entrypoint (``tasks.agent_tasks.execute_agent_run``) closes the run from the
returned :class:`RunOutcome`. (``CodingAgentEngine`` delegates to ``stream_run``, which closes +
emits the live ``run_completed`` frame itself; the entrypoint's follow-up close is an idempotent
no-op — see ``run_lifecycle.close_run``.)

Accountability unchanged: engines run against the run's own scope and every write still goes
through the ros MCP's human-gated tools. No engine can approve, advance readiness, mark an AC
met, waive, or ship — the port is execution plumbing, not an authority grant.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.agent_trace import AgentRun

logger = logging.getLogger(__name__)


@dataclass
class RunOutcome:
    """Normalized result of executing a run — what the entrypoint closes the run with."""
    status: str = "completed"                 # a terminal RUN_STATUSES value
    outcome: Optional[str] = None             # human summary, stored on AgentRun.outcome
    detail: dict = field(default_factory=dict)  # engine-specific extras (not persisted by default)


class RunEngine(ABC):
    """Executes one already-opened :class:`AgentRun`, rehydrating from ``run.engine_input``."""

    runtime: str = ""

    @abstractmethod
    def execute(self, db: Session, run: AgentRun) -> RunOutcome:
        """Run ``run`` to completion. May raise; the entrypoint fails the run on an exception."""
        raise NotImplementedError


_REGISTRY: dict[str, RunEngine] = {}


def register(engine: RunEngine) -> RunEngine:
    """Register an engine under its ``runtime`` key (idempotent; last registration wins)."""
    if not engine.runtime:
        raise ValueError("RunEngine must declare a non-empty runtime")
    _REGISTRY[engine.runtime] = engine
    return engine


# Default engine for legacy/unlabelled runs. The only background-run path before the port was
# the coding agent, so a run with no ``runtime`` set resolves there.
DEFAULT_RUNTIME = "coding_agent"


def resolve_engine(runtime: Optional[str]) -> RunEngine:
    """The engine for ``runtime`` (falling back to :data:`DEFAULT_RUNTIME` when unset).

    Raises ``ValueError`` for a recognized-but-unavailable runtime (e.g. ``langgraph`` before
    it ships) or an unknown one, so a misrouted run fails loudly rather than silently no-oping.
    """
    key = runtime or DEFAULT_RUNTIME
    engine = _REGISTRY.get(key)
    if engine is None:
        raise ValueError(f"no RunEngine registered for runtime {key!r}")
    return engine


# ── coding_agent — the /agent path (real long-lived background run) ──────────────

class CodingAgentEngine(RunEngine):
    runtime = "coding_agent"

    def execute(self, db: Session, run: AgentRun) -> RunOutcome:
        from ..agent import AgentConfig
        from . import coding_agent_runner

        params = run.engine_input or {}
        prompt = params.get("prompt") or ""
        workdir = params.get("workdir") or run.cwd or "."
        config = AgentConfig(
            workdir=workdir,
            model=params.get("model") or run.model or settings.CODING_AGENT_MODEL,
            allow_write=bool(params.get("allow_write", False)),
            allow_bash=bool(params.get("allow_bash", False)),
        )
        # stream_run persists every step, closes the run, and emits the run_completed frame —
        # behaviour-identical to the pre-port ``run_coding_agent`` task. On agent error it
        # records an error row, fails the run, and re-raises (the entrypoint logs + returns).
        result = coding_agent_runner.stream_run(db, run=run, prompt=prompt, config=config)
        return RunOutcome(
            status="completed",
            outcome=(result.text or "")[:2000],
            detail={"steps": result.steps, "stop_reason": result.stop_reason},
        )


# ── spec_agent — today's in-process conversational spec assistant ────────────────

class SpecAgentEngine(RunEngine):
    runtime = "spec_agent"

    def execute(self, db: Session, run: AgentRun) -> RunOutcome:
        from ..models.document import Document
        from . import spec_agent

        params = run.engine_input or {}
        doc_id = params.get("document_id")
        document = db.query(Document).filter(Document.id == doc_id).first() if doc_id else None
        if document is None:
            return RunOutcome(status="failed",
                              outcome="spec_agent run has no resolvable document_id")

        # Behaviour-identical to a direct ``spec_agent.chat`` call (synchronous, no side effects
        # on the doc — it proposes; a human applies). The reply becomes the run outcome; the
        # proposal + resolved refs ride along in detail for the caller.
        res = spec_agent.chat(
            db, document,
            messages=params.get("messages") or [],
            model=params.get("model") or run.model,
            refs=params.get("refs"),
        )
        return RunOutcome(
            status="completed",
            outcome=(res.get("reply") or "")[:2000],
            detail={
                "proposed_content": res.get("proposed_content"),
                "resolved_refs": res.get("resolved_refs") or [],
                "enabled": res.get("enabled", True),
            },
        )


# ── spec_planner — spec → epic + INVEST stories, streamed into the run timeline ──

# Inline preview cap for the persisted thinking / plan-summary rows (mirrors coding_agent_runner).
_PLAN_PREVIEW_MAX = 2000


def _plan_summary(plan: dict) -> str:
    """A one-line human summary of a plan proposal, for the run outcome + the plan trace row."""
    if not plan.get("enabled", False):
        return plan.get("reason") or "The spec planner is not enabled for this workspace."
    epic = ((plan.get("epic") or {}).get("title") or "").strip() or "(untitled epic)"
    n = len(plan.get("stories") or [])
    q = len(plan.get("clarifying_questions") or [])
    return (f"Proposed epic “{epic}” with {n} user "
            f"stor{'y' if n == 1 else 'ies'} and {q} clarifying "
            f"question{'' if q == 1 else 's'}.")


class SpecPlannerEngine(RunEngine):
    runtime = "spec_planner"

    def execute(self, db: Session, run: AgentRun) -> RunOutcome:
        from ..models.document import Document
        from . import run_lifecycle, run_stream, spec_planner, spec_questions
        from .coding_agent_runner import RunEventWriter

        params = run.engine_input or {}
        doc_id = params.get("document_id")
        document = db.query(Document).filter(Document.id == doc_id).first() if doc_id else None
        if document is None:
            return RunOutcome(status="failed",
                              outcome="spec_planner run has no resolvable document_id")

        # Prefer the run's own denormalized repo (a planner run is stamped with it at launch and
        # is not bound to an issue, so repo_id_for_run — which resolves via a bound bead — would
        # return None and the fleet stream would drop its frames fail-closed).
        repo_id = run.repository_id
        if repo_id is None:
            try:
                repo_id = run_lifecycle.repo_id_for_run(db, run)
            except Exception:
                repo_id = None

        writer = RunEventWriter(db, run, repo_id=repo_id)
        writer.record_kickoff(f"Plan spec: {document.title}")

        # Live token stream: thinking + JSON deltas as ephemeral frames the run inspector can
        # render as the planner works. They are NOT persisted per-token — the durable timeline
        # gets one thinking row + the final structured plan row below (which survive the
        # /events refetch on run_completed). We accumulate the thinking summary for that row.
        thinking_buf: list[str] = []

        def on_delta(kind: str, text: str) -> None:
            if kind == "thinking":
                thinking_buf.append(text)
            try:
                run_stream.publish(
                    str(run.id),
                    {"type": f"{kind}_delta", "run_id": str(run.id), "text": text},
                    repo_id=repo_id,
                )
            except Exception:  # streaming is best-effort; the persisted rows are the record
                pass

        # Honor recorded answers to this spec's clarifying questions when the caller didn't pass
        # explicit ones — so re-planning after a human answers gets a sharper plan (atlas #263).
        answers = params.get("answers") or spec_questions.answered_pairs(db, document.id)
        plan = spec_planner.propose_plan(
            db, document,
            answers=answers,
            model=params.get("model") or run.model,
            on_delta=on_delta,
        )
        # Persist the plan's clarifying questions so they can be answered in the UI (deduped).
        try:
            spec_questions.capture(db, document, plan.get("clarifying_questions") or [], "spec_planner")
        except Exception:  # pragma: no cover - capture is best-effort
            pass

        thinking = "".join(thinking_buf).strip()
        if thinking:
            writer.write(type="thinking", role="assistant", preview=thinking[:_PLAN_PREVIEW_MAX])
        summary = _plan_summary(plan)
        # The structured plan rides in payload so the UI can render it; preview is the summary.
        writer.write(type="message", role="assistant", preview=summary[:_PLAN_PREVIEW_MAX],
                     payload=plan)

        return RunOutcome(status="completed", outcome=summary[:2000], detail={"plan": plan})


register(CodingAgentEngine())
register(SpecAgentEngine())
register(SpecPlannerEngine())

# ``langgraph`` intentionally NOT registered yet (design 31888b75). resolve_engine('langgraph')
# raises a clear ValueError until the LangGraphEngine adapter lands — a per-runtime driver swap,
# not a rewrite (state already lives in Postgres via engine_input + the trace events).
