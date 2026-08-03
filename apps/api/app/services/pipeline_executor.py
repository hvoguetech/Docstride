"""Pipeline executor (atlas #377, lifecycle-execution phase).

Runs an agent pipeline against a target spec document: validate the graph, then walk it in
TOPOLOGICAL order and dispatch each node's agent through its RunEngine — PAUSING at the human gates
between lifecycle phases. v1 gate: a Plan node (``spec_planner`` runtime) waits until the spec is
approved (``readiness == 'agent_ready'``). ``PipelineRun.cursor`` remembers where a paused run
stopped, so ``resume`` picks up exactly there. Each node PROPOSES only; the human RELEASES the gate.

The Spec phase (a ``spec_writer`` node) already delegates to the #436 spec_pipeline; this layer
composes whole agents across the lifecycle and owns the gates between them.
"""

from __future__ import annotations

import logging

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.agent_pipeline import AgentPipeline
from ..models.pipeline_run import PipelineRun
from ..models.agent_trace import AgentRun
from ..models.document import Document
from ..models.workspace import Workspace
from . import agent_registry, pipeline_validation

logger = logging.getLogger(__name__)

_TERMINAL_PIPELINE = ("completed", "failed")


def _topo_order(nodes: list, edges: list) -> list:
    """Kahn's algorithm (stable). Assumes a DAG (validation blocks cycles)."""
    ids = [n.get("id") for n in nodes if n.get("id")]
    idset = set(ids)
    adj = {i: [] for i in ids}
    indeg = {i: 0 for i in ids}
    for e in edges or []:
        s, t = e.get("source"), e.get("target")
        if s in idset and t in idset and s != t:
            adj[s].append(t)
            indeg[t] += 1
    queue = [i for i in ids if indeg[i] == 0]
    order: list = []
    while queue:
        u = queue.pop(0)
        order.append(u)
        for v in adj[u]:
            indeg[v] -= 1
            if indeg[v] == 0:
                queue.append(v)
    return order if len(order) == len(ids) else ids


def _gate_before(agent, document) -> str | None:
    """A human-gate precondition for running ``agent``'s phase, or None if clear. v1: a Plan phase
    (``spec_planner``) requires the spec to be approved first — humans release the plan gate."""
    if agent.runtime == "spec_planner":
        readiness = getattr(document, "readiness", None) if document is not None else None
        if readiness != "agent_ready":
            return "Awaiting spec approval (mark the spec agent-ready) before planning."
    return None


def _run_connector_node(db: Session, workspace, data: dict) -> dict:
    """Execute a connector-action node DETERMINISTICALLY (no LLM, no VM — atlas #534). Resolves the
    workspace-scoped ConnectorConnection and runs the action via the shared fast-path. Returns
    ``{ok, output, error}``; never raises (failures come back as ok=False so the loop records them)."""
    from ..models.connector_connection import ConnectorConnection
    from . import connector_engine
    cid = data.get("connectionId")
    action = (data.get("actionName") or "").strip()
    conn = (
        db.query(ConnectorConnection)
        .filter(ConnectorConnection.workspace_id == workspace.id, ConnectorConnection.id == cid)
        .first()
        if cid else None
    )
    if conn is None:
        return {"ok": False, "output": "", "error": "connection not found for this workspace"}
    if not action:
        return {"ok": False, "output": "", "error": "no action configured on this node"}
    try:
        return connector_engine.resolve_connector_engine(conn.engine).run_action(
            db, workspace, conn, action, data.get("input"))
    except Exception as e:  # ActivepiecesError or anything unexpected → a failed node, not a crash
        return {"ok": False, "output": "", "error": getattr(e, "detail", None) or str(e)}


# ── node→node data-flow (atlas #536) — {{ }} template resolution over prior node outputs ──

import json as _json  # noqa: E402
import re as _re       # noqa: E402

_TMPL = _re.compile(r"\{\{\s*([^}]+?)\s*\}\}")


def _dig(data, path: str):
    """Follow a dotted path (``a.b.0.c``) into a structured output; ``None`` if it doesn't resolve."""
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        else:
            return None
        if cur is None:
            return None
    return cur


def _stringify(val) -> str:
    if val is None:
        return ""
    if isinstance(val, (dict, list)):
        return _json.dumps(val)
    return str(val)


def _lookup_ref(expr: str, out_by_id: dict, predecessors: list, pipeline_input: str) -> str:
    expr = expr.strip()
    if expr == "input":
        return pipeline_input or ""
    if expr == "upstream":
        return "\n\n".join((out_by_id.get(p, {}).get("output") or "") for p in predecessors).strip()
    m = _re.match(r"^nodes\.([^.]+)\.output(?:\.(.+))?$", expr)
    if m:
        st = out_by_id.get(m.group(1)) or {}
        if not m.group(2):
            return st.get("output") or ""
        return _stringify(_dig(st.get("output_data"), m.group(2)))
    return ""  # unknown reference → empty (keeps a stray {{…}} from blocking the run)


def _resolve_str(text, out_by_id, predecessors, pipeline_input):
    if not isinstance(text, str) or "{{" not in text:
        return text
    return _TMPL.sub(lambda mm: _lookup_ref(mm.group(1), out_by_id, predecessors, pipeline_input), text)


def _resolve_deep(obj, out_by_id, predecessors, pipeline_input):
    """Resolve templates in a string, or recursively through a connector input's dict/list values."""
    if isinstance(obj, dict):
        return {k: _resolve_deep(v, out_by_id, predecessors, pipeline_input) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_deep(v, out_by_id, predecessors, pipeline_input) for v in obj]
    return _resolve_str(obj, out_by_id, predecessors, pipeline_input)


def start(db: Session, workspace, pipeline: AgentPipeline, document, repository, user,
          pipeline_input: Optional[str] = None) -> PipelineRun:
    """Validate the pipeline, create a PipelineRun, and enqueue execution. Raises 422 if the graph
    has any validation error (a run must not dispatch an invalid pipeline). ``pipeline_input`` is the
    optional goal/payload for a doc-less general run (exposed to nodes as ``{{ input }}``)."""
    issues = pipeline_validation.validate_pipeline(db, workspace, pipeline.graph or {})
    errors = [i for i in issues if i.get("level") == "error"]
    if errors:
        raise HTTPException(status_code=422, detail={"message": "Pipeline has validation errors", "issues": errors})

    pr = PipelineRun(
        workspace_id=workspace.id, pipeline_id=pipeline.id,
        document_id=(document.id if document else None),
        repository_id=(repository.id if repository else None),
        status="pending", cursor=0, node_states=[], started_by_id=user.id,
        input=(pipeline_input or None),
    )
    db.add(pr)
    db.commit()
    db.refresh(pr)
    from . import pipeline_runtime
    pipeline_runtime.resolve_pipeline_runtime().launch(str(pr.id))
    return pr


def resume(db: Session, pr: PipelineRun) -> PipelineRun:
    """Resume a paused ('waiting') run — re-checks the gate at ``cursor`` and continues if it's now
    clear (i.e. the human approved the spec). No-op for a run that isn't waiting."""
    if pr.status != "waiting":
        raise HTTPException(status_code=409, detail=f"Pipeline run is {pr.status}, not waiting")
    pr.status = "pending"
    pr.gate_reason = None
    db.commit()
    from . import pipeline_runtime
    pipeline_runtime.resolve_pipeline_runtime().resume(str(pr.id))
    return pr


def _enqueue(pipeline_run_id: str) -> None:
    from ..tasks.agent_tasks import execute_pipeline
    execute_pipeline.delay(pipeline_run_id)


def execute(pipeline_run_id: str) -> None:
    """Worker entrypoint: run the pipeline's phases from ``cursor``, pausing at human gates."""
    from ..core.database import SessionLocal
    from ..tasks.agent_tasks import execute_agent_run

    db = SessionLocal()
    try:
        pr = db.query(PipelineRun).filter(PipelineRun.id == pipeline_run_id).first()
        if pr is None:
            logger.error("execute_pipeline: %s not found", pipeline_run_id)
            return
        if pr.status in _TERMINAL_PIPELINE:
            return

        pipeline = db.query(AgentPipeline).filter(AgentPipeline.id == pr.pipeline_id).first()
        workspace = db.query(Workspace).filter(Workspace.id == pr.workspace_id).first()
        document = db.query(Document).filter(Document.id == pr.document_id).first() if pr.document_id else None
        graph = (pipeline.graph if pipeline else {}) or {}
        nodes = graph.get("nodes") or []
        edges = graph.get("edges") or []
        agents = {a.key: a for a in agent_registry.list_agents(db, workspace)}
        node_by_id = {n.get("id"): n for n in nodes}
        order = _topo_order(nodes, edges)
        # Predecessor map (for {{ upstream }}) + the pipeline-level input ({{ input }}) — atlas #536.
        preds = {n: [] for n in order}
        for e in edges or []:
            s, t = e.get("source"), e.get("target")
            if t in preds and s is not None:
                preds[t].append(s)
        pipeline_input = pr.input

        pr.status = "running"
        db.commit()
        states = list(pr.node_states or [])

        for i in range(int(pr.cursor or 0), len(order)):
            nid = order[i]
            node = node_by_id.get(nid)
            data = (node.get("data") or {}) if node else {}
            kind = data.get("kind") or "agent"
            # Data-flow context: outputs of already-run nodes + this node's direct predecessors.
            out_by_id = {s["node_id"]: s for s in states if s.get("node_id")}
            preds_i = preds.get(nid, [])

            # ── connector-action node: deterministic AP action, no agent/LLM/VM (atlas #534) ──
            if kind == "connector":
                existing = next((s for s in states if s.get("node_id") == nid), None)
                # Optional approval gate: pause ONCE on first encounter; a resume past it IS the
                # approval (unlike the spec gate, there's no changing condition to re-check).
                if bool(data.get("requireApproval")) and existing is None:
                    states.append({"node_id": nid, "kind": "connector",
                                   "connection_id": data.get("connectionId"),
                                   "action_name": data.get("actionName"), "status": "waiting"})
                    pr.node_states = list(states); pr.cursor = i; pr.status = "waiting"
                    pr.gate_reason = (f"Approve “{data.get('actionName') or 'action'}” on "
                                      f"{data.get('label') or 'connector'}")
                    db.commit()
                    logger.info("execute_pipeline %s paused at connector node %s (approval)", pipeline_run_id, nid)
                    return
                # Resolve {{ }} references in the action inputs against upstream outputs, then run.
                cdata = dict(data)
                cdata["input"] = _resolve_deep(data.get("input"), out_by_id, preds_i, pipeline_input)
                result = _run_connector_node(db, workspace, cdata)
                st = existing if existing is not None else {
                    "node_id": nid, "kind": "connector",
                    "connection_id": data.get("connectionId"), "action_name": data.get("actionName")}
                st.update({"status": "completed" if result.get("ok") else "failed",
                           "output": (result.get("output") or "")[:4000],
                           "output_data": result.get("data"), "error": result.get("error")})
                if existing is None:
                    states.append(st)
                pr.node_states = list(states)
                if not result.get("ok"):
                    pr.cursor = i; pr.status = "failed"; db.commit(); return
                pr.cursor = i + 1; db.commit()
                continue

            akey = data.get("agentKey")
            agent = agents.get(akey) if akey else None
            if agent is None:
                states.append({"node_id": nid, "agent_key": akey, "run_id": None, "status": "failed"})
                pr.node_states = list(states); pr.cursor = i; pr.status = "failed"; db.commit()
                return

            # Human gate: pause BEFORE a phase whose precondition isn't met, remembering the cursor.
            gate = _gate_before(agent, document)
            if gate:
                pr.cursor = i; pr.status = "waiting"; pr.gate_reason = gate; db.commit()
                logger.info("execute_pipeline %s paused at node %s: %s", pipeline_run_id, nid, gate)
                return

            model = agent.model or settings.SPEC_EXTRACTION_MODEL
            # Resolve {{ }} references in the node's instruction against upstream outputs (atlas #536).
            instruction = _resolve_str(data.get("prompt", ""), out_by_id, preds_i, pipeline_input)
            run = AgentRun(
                agent_user_id=pr.started_by_id, agent_name=(agent.display_name or agent.key), model=model,
                repository_id=pr.repository_id, workspace_id=pr.workspace_id, issue_id=None,
                runtime=agent.runtime,
                engine_input={
                    "document_id": (str(pr.document_id) if pr.document_id else None),
                    "model": model, "prompt": instruction, "instruction": instruction,
                    "agent_key": akey, "workspace_id": str(pr.workspace_id),
                    "pipeline_run_id": str(pr.id), "node_id": nid,
                },
                status="running",
            )
            db.add(run); db.commit(); db.refresh(run)
            states.append({"node_id": nid, "agent_key": akey, "run_id": str(run.id), "status": "running"})
            pr.node_states = list(states); db.commit()

            try:
                execute_agent_run.run(str(run.id))   # synchronous: execute engine + close the run
            except Exception:
                logger.exception("execute_pipeline: node %s run failed", nid)

            db.refresh(run)
            states[-1]["status"] = run.status
            # Capture the run's output for downstream data-flow: summary text + structured result.
            states[-1]["output"] = (run.outcome or "")[:4000]
            states[-1]["output_data"] = run.output_data
            pr.node_states = list(states)
            if run.status == "failed":
                pr.cursor = i; pr.status = "failed"; db.commit(); return
            if run.status == "waiting":       # a node itself paused (e.g. LangGraph interrupt)
                pr.cursor = i; pr.status = "waiting"
                pr.gate_reason = "A step is awaiting input."
                db.commit(); return
            pr.cursor = i + 1
            db.commit()

        pr.status = "completed"
        db.commit()
        logger.info("execute_pipeline %s completed (%d nodes)", pipeline_run_id, len(states))
    finally:
        db.close()
