"""Coding delegation (atlas #259 M5) — hand a coding task to a sandboxed `claude -p` E2B run.

``dispatch_coding_run`` opens a child ``AgentRun`` (the thing the frontend watches + the capture
bridge fills with AgentTraceEvent), then dispatches the E2B ``claude -p`` run via
``orchestrator_client``, threading ``run_id`` through so the orchestrator pushes its stream-json +
completion back to this run. ``make_coding_node`` wraps that as a LangGraph node: dispatch, then
``interrupt`` so the graph pauses (``waiting``) until the E2B run completes and
``api.agent_bridge.agent-completed`` resumes it.

The initialization of Claude Code itself is unchanged — this only *dispatches* it and wires the
capture/resume loop around it.
"""

from __future__ import annotations

import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..models.agent_trace import AgentRun

logger = logging.getLogger(__name__)


def dispatch_coding_run(db: Session, *, repository, prompt: str,
                        agent_user_id=None, issue=None, resume_run_id: Optional[str] = None,
                        lane_id: Optional[str] = None, role: Optional[str] = None) -> AgentRun:
    """Open a child coding run and dispatch it to the E2B orchestrator. Returns the AgentRun (its
    id is the correlation key the orchestrator posts back to). ``resume_run_id`` = the LangGraph
    run to resume when this coding run completes (None for a standalone coding run)."""
    from . import orchestrator_client

    run = AgentRun(
        agent_user_id=agent_user_id,
        agent_name="claude-code-e2b",
        repository_id=repository.id,
        workspace_id=repository.workspace_id,
        issue_id=(issue.id if issue is not None else None),
        runtime="coding_agent",
        engine_input={"prompt": prompt, "resume_run_id": resume_run_id},
        status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    orchestrator_client.dispatch_run(
        ws_id=str(repository.workspace_id or repository.id),
        prompt=prompt,
        run_id=str(run.id),
        repo_url=getattr(repository, "github_url", None),
        lane_id=lane_id,
        role=role,
        stack=getattr(repository, "project_type", None),
    )
    return run


def launch_coding_graph(db: Session, *, repository, prompt: str, agent_user_id=None,
                        issue=None) -> AgentRun:
    """Open a ``langgraph`` run that executes the coding graph (delegates the actual coding to a
    ``claude -p`` E2B run) and dispatch it through the port. Returns the graph run."""
    from . import agent_dispatcher
    run = AgentRun(
        agent_user_id=agent_user_id, agent_name="coding-graph",
        repository_id=repository.id, workspace_id=repository.workspace_id,
        issue_id=(issue.id if issue is not None else None),
        runtime="langgraph",
        engine_input={"graph": "coding", "prompt": prompt},
        status="running",
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    agent_dispatcher.get_dispatcher().dispatch(str(run.id))
    return run


def make_coding_node(db: Session, repository, *, graph_run: AgentRun, agent_user_id=None, issue=None):
    """A LangGraph node that delegates coding to a `claude -p` E2B run and pauses the graph until
    it finishes. State must carry ``prompt``; the node stores the child ``coding_run_id`` and the
    E2B result (injected on resume) back into state."""
    from langgraph.types import interrupt

    def coding_node(state: dict) -> dict:
        prompt = state.get("prompt") or ""
        child = dispatch_coding_run(
            db, repository=repository, prompt=prompt, agent_user_id=agent_user_id,
            issue=issue, resume_run_id=str(graph_run.id),
        )
        # Pause: the graph checkpoints here and resumes when agent-completed calls resume_run with
        # the coding result (see api/agent_bridge). The child run streams live meanwhile.
        result = interrupt({"awaiting": "coding_run", "coding_run_id": str(child.id)})
        return {"coding_run_id": str(child.id), "coding_result": result}

    return coding_node
