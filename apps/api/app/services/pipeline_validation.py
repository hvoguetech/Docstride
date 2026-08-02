"""Pipeline graph validation (atlas #377).

Structural + semantic checks over a pipeline graph (``{nodes, edges}``) against the workspace's
agent catalog. This is the AUTHORITATIVE gate — a run must not dispatch a pipeline with any
``error`` issue. The builder mirrors these rules client-side for instant inline feedback
(``apps/web/lib/pipeline-validate.ts`` — keep the two in sync).

Returns a list of issues: ``{level: 'error'|'warning', code, message, node_id?}``. ``error`` blocks
a run; ``warning`` is advisory. Human-only actions (close/approve/waive/release) are structurally
impossible to grant, so no accountability check is needed here — but a future execution phase can
add data-flow checks (does a consumer node's upstream actually produce what it needs).
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from . import agent_registry, agent_role_registry


def _issue(level: str, code: str, message: str, node_id=None) -> dict:
    d = {"level": level, "code": code, "message": message}
    if node_id is not None:
        d["node_id"] = node_id
    return d


def validate_pipeline(db: Session, workspace, graph: dict) -> list[dict]:
    graph = graph or {}
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    issues: list[dict] = []

    if not nodes:
        return [_issue("warning", "empty", "The pipeline has no nodes yet.")]

    agents = {a.key: a for a in agent_registry.list_agents(db, workspace)}
    # Connector nodes (atlas #534): the workspace's connection ids + the enabled check.
    from ..models.connector_connection import ConnectorConnection
    connection_ids = {
        str(r[0]) for r in
        db.query(ConnectorConnection.id).filter(ConnectorConnection.workspace_id == workspace.id)
    }
    try:
        from ..api.connectors import _connector_enabled
    except Exception:  # never let an import shape break validation
        _connector_enabled = None

    node_ids: set = set()
    for n in nodes:
        nid = n.get("id")
        if nid is None:
            issues.append(_issue("error", "node_no_id", "A node is missing an id."))
            continue
        if nid in node_ids:
            issues.append(_issue("error", "duplicate_node", "Duplicate node id.", nid))
        node_ids.add(nid)

        data = n.get("data") or {}
        kind = data.get("kind") or "agent"
        if kind == "connector":
            if not data.get("connectionId"):
                issues.append(_issue("error", "connector_no_connection", "Connector node has no connection selected.", nid))
            elif str(data.get("connectionId")) not in connection_ids:
                issues.append(_issue("error", "unknown_connection", "Connector node references a connection that no longer exists.", nid))
            if not (data.get("actionName") or "").strip():
                issues.append(_issue("error", "connector_no_action", "Connector node has no action selected.", nid))
            ckey = data.get("connectorKey")
            if ckey and _connector_enabled is not None and not _connector_enabled(ckey):
                issues.append(_issue("warning", "connector_disabled", "This connector isn’t enabled for this workspace.", nid))
            continue

        akey = data.get("agentKey")
        agent = agents.get(akey) if akey else None
        if agent is None:
            issues.append(_issue("error", "unknown_agent", "Node references an agent that no longer exists.", nid))
            continue
        if not agent.enabled:
            issues.append(_issue("warning", "agent_disabled", f"Agent “{agent.display_name}” is disabled.", nid))
        if agent.runtime == "langgraph":
            issues.append(_issue("warning", "runtime_unavailable", "The LangGraph runtime is not available yet (scaffold).", nid))
        caps = agent_role_registry.capabilities_for(db, workspace, agent.role_key)
        effective = caps if caps is not None else list(agent.tool_policy or [])
        if not effective:
            issues.append(_issue("warning", "no_capabilities", f"Agent “{agent.display_name}” has no capabilities to act with.", nid))

    # Edges: build adjacency; flag dangling + self-loops.
    adj: dict = {nid: [] for nid in node_ids}
    indeg: dict = {nid: 0 for nid in node_ids}
    for e in edges:
        s, t = e.get("source"), e.get("target")
        if s not in node_ids or t not in node_ids:
            issues.append(_issue("error", "dangling_edge", "An edge points at a node that doesn't exist."))
            continue
        if s == t:
            issues.append(_issue("error", "self_loop", "A node connects to itself.", s))
            continue
        adj[s].append(t)
        indeg[t] += 1

    # Cycle detection (DFS colouring) — a pipeline must be a DAG.
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {nid: WHITE for nid in node_ids}
    has_cycle = False

    def dfs(start) -> None:
        nonlocal has_cycle
        stack = [(start, iter(adj[start]))]
        color[start] = GRAY
        while stack:
            u, it = stack[-1]
            advanced = False
            for v in it:
                if color[v] == GRAY:
                    has_cycle = True
                elif color[v] == WHITE:
                    color[v] = GRAY
                    stack.append((v, iter(adj[v])))
                    advanced = True
                    break
            if not advanced:
                color[u] = BLACK
                stack.pop()

    for nid in node_ids:
        if color[nid] == WHITE:
            dfs(nid)
    if has_cycle:
        issues.append(_issue("error", "cycle", "The pipeline has a cycle — it must be a directed acyclic graph."))

    # Start nodes + reachability.
    starts = [nid for nid in node_ids if indeg[nid] == 0]
    if not starts and not has_cycle:
        issues.append(_issue("error", "no_start", "No start node — every node has an incoming edge."))
    elif starts:
        seen = set(starts)
        stack = list(starts)
        while stack:
            u = stack.pop()
            for v in adj[u]:
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        for nid in node_ids:
            if nid not in seen:
                issues.append(_issue("warning", "unreachable", "This node isn't reachable from a start node.", nid))

    return issues
