"""E2B capture bridge API (atlas #259 M5) — the orchestrator pushes a `claude -p` run's
decisions here so they become AgentTraceEvent rows + live SSE frames.

- ``POST /runs/{run_id}/agent-events``   — a batch of Claude Code stream-json events → persisted +
  streamed (RunEventWriter), so the E2B run shows up live in the run inspector.
- ``POST /runs/{run_id}/agent-completed`` — the run finished: close it (from the result), fire
  reflection, and (if it was delegated by a LangGraph graph) resume that graph.

Secret-gated (``X-Orchestrator-Secret`` == ``ORCHESTRATOR_INGEST_SECRET``): the orchestrator is on
a private network and authenticates with this shared secret, not a user token.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.config import settings
from ..core.database import get_db
from ..models.agent_trace import AgentRun

logger = logging.getLogger(__name__)

router = APIRouter()


def _require_ingest_secret(x_orchestrator_secret: Optional[str] = Header(None)) -> None:
    expected = settings.ORCHESTRATOR_INGEST_SECRET
    if not expected or x_orchestrator_secret != expected:
        raise HTTPException(status_code=401, detail="invalid or missing orchestrator secret")


def _run_or_404(db: Session, run_id: str) -> AgentRun:
    run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


class AgentEventsRequest(BaseModel):
    events: list = []           # raw Claude Code stream-json event dicts


class AgentCompletedRequest(BaseModel):
    result: str = ""
    is_error: bool = False
    # Optional: the graph run to resume (when this run was delegated by a LangGraph code-node).
    resume_value: Optional[dict] = None


@router.post("/{run_id}/agent-events")
async def ingest_agent_events(run_id: str, body: AgentEventsRequest,
                              db: Session = Depends(get_db),
                              _: None = Depends(_require_ingest_secret)):
    """Persist + stream a batch of the E2B run's stream-json events."""
    from ..services import agent_event_ingest
    run = _run_or_404(db, run_id)
    written = agent_event_ingest.ingest_stream_events(db, run, body.events)
    return {"run_id": run_id, "ingested": written}


@router.post("/{run_id}/agent-completed")
async def agent_completed(run_id: str, body: AgentCompletedRequest,
                          db: Session = Depends(get_db),
                          _: None = Depends(_require_ingest_secret)):
    """The E2B run finished: close it, fire reflection, and resume the delegating graph if any."""
    from ..services import run_lifecycle
    from ..tasks.agent_tasks import _maybe_trigger_reflection

    run = _run_or_404(db, run_id)
    if run.status not in ("completed", "failed", "aborted"):
        run_lifecycle.close_run(db, run, status=("failed" if body.is_error else "completed"),
                                outcome=(body.result or "")[:2000])
        db.commit()
    _maybe_trigger_reflection(db, run)

    # If a LangGraph graph delegated this coding run, resume it with the result.
    resumed = None
    parent_id = (run.engine_input or {}).get("resume_run_id")
    if parent_id:
        resumed = _resume_parent(db, parent_id, body.resume_value or {"result": body.result, "is_error": body.is_error})

    return {"run_id": run_id, "status": run.status, "resumed_parent": resumed}


def _resume_parent(db: Session, parent_id: str, resume_value) -> Optional[dict]:
    """Best-effort: resume the parent LangGraph run from its checkpoint with the coding result."""
    from ..services import langgraph_engine, run_lifecycle
    parent = db.query(AgentRun).filter(AgentRun.id == parent_id).first()
    if parent is None:
        return None
    try:
        outcome = langgraph_engine.resume_run(db, parent, resume_value)
        # Resuming un-pauses the graph: waiting → running, then either it pauses again (waiting)
        # or completes. close_run only transitions a `running` run, so lift it off `waiting` first.
        if parent.status == "waiting":
            parent.status = "running"
        if outcome.status == "waiting":
            parent.status = "waiting"
        elif parent.status not in ("completed", "failed", "aborted"):
            run_lifecycle.close_run(db, parent, status=outcome.status, outcome=outcome.outcome)
        db.commit()
        return {"run_id": str(parent.id), "status": parent.status}
    except Exception:  # pragma: no cover - resume is best-effort; the reaper backstops stuck runs
        logger.exception("agent_completed: failed to resume parent run %s", parent_id)
        return None
