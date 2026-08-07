"""General agent-task RunEngine (atlas #536) — an agent + an instruction → an output.

Unlike the spec engines (which require a target document and PROPOSE to it), an ``agent_task`` node
runs a workspace agent against a free instruction (plus any upstream pipeline outputs the executor
already substituted) and returns a result. It's the general node that makes pipelines agent-ACTION
orchestration, not just a spec lifecycle. v1 is reasoning-only via ``stream_llm``; a tool-enabled
agent_task (ros MCP / the connector MCP mid-task) is a fast-follow.

Output: the answer text → ``AgentRun.outcome`` (a human summary) AND, when the answer is JSON, the
parsed value → ``AgentRun.output_data`` (the STRUCTURED result a downstream node references via
``{{ nodes.X.output.field }}``).
"""

from __future__ import annotations

import json
import logging

from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun
from . import run_engine

logger = logging.getLogger(__name__)

_DEFAULT_SYSTEM = (
    "You are a capable task agent inside a workflow pipeline. Do exactly what the instruction asks, "
    "using any provided context, then stop. Be concise and return only the result. If the instruction "
    "asks for structured data, return valid JSON and nothing else."
)
_PREVIEW_MAX = 2000


def _maybe_json(text: str):
    """Parse an agent answer as JSON when it is one (tolerating ```json fences); else ``None``."""
    s = (text or "").strip()
    if s.startswith("```"):
        s = s.strip("`").strip()
        nl = s.find("\n")
        if nl != -1 and s[:nl].strip().lower() in ("json", ""):
            s = s[nl + 1:].strip()
    if not s or s[0] not in "{[":
        return None
    try:
        return json.loads(s)
    except Exception:
        return None


class AgentTaskEngine(run_engine.RunEngine):
    runtime = "agent_task"

    def execute(self, db: Session, run: AgentRun) -> run_engine.RunOutcome:
        from ..models.workspace import Workspace
        from ..models.repository import Repository
        from . import agent_registry, llm, run_stream
        from .coding_agent_runner import RunEventWriter

        params = run.engine_input or {}
        instruction = (params.get("instruction") or params.get("prompt") or "").strip()
        if not instruction:
            return run_engine.RunOutcome(status="failed", outcome="agent_task run has no instruction")

        ws = db.query(Workspace).filter(Workspace.id == run.workspace_id).first()
        repo = (db.query(Repository).filter(Repository.id == run.repository_id).first()
                if run.repository_id else None)

        # Governed prompt/model (role-inherited via the agent control plane); generic fallback.
        system = _DEFAULT_SYSTEM
        model = params.get("model") or run.model
        akey = params.get("agent_key")
        if ws is not None and akey:
            try:
                cfg = agent_registry.get_effective_config(db, ws, repo, akey)
                if cfg:
                    if cfg.prompt and cfg.prompt.get("system"):
                        system = cfg.prompt["system"]
                    model = model or cfg.model
            except Exception:  # governance resolution must never crash the run
                pass

        writer = RunEventWriter(db, run, repo_id=run.repository_id)
        writer.record_kickoff(instruction[:_PREVIEW_MAX])
        thinking_buf: list[str] = []

        def on_delta(kind: str, text: str) -> None:
            if kind == "thinking":
                thinking_buf.append(text)
            try:
                run_stream.publish(str(run.id),
                                   {"type": f"{kind}_delta", "run_id": str(run.id), "text": text},
                                   repo_id=run.repository_id)
            except Exception:  # streaming is best-effort; the persisted rows are the record
                pass

        answer = llm.stream_llm(system, instruction, model=model, on_delta=on_delta,
                                stage="coding_agent", workspace_slug=(ws.slug if ws else None))
        if answer is None:
            return run_engine.RunOutcome(
                status="failed", outcome="agent_task produced no output (LLM disabled or failed)")

        thinking = "".join(thinking_buf).strip()
        if thinking:
            writer.write(type="thinking", role="assistant", preview=thinking[:_PREVIEW_MAX])
        writer.write(type="message", role="assistant", preview=answer[:_PREVIEW_MAX])

        # Structured output for pipeline data-flow: the parsed JSON when the answer is JSON.
        data = _maybe_json(answer)
        run.output_data = data
        db.commit()

        return run_engine.RunOutcome(status="completed", outcome=answer[:2000],
                                     detail={"output_data": data})


register = run_engine.register(AgentTaskEngine())
