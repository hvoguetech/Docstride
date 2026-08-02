/**
 * Client-side pipeline graph validation (atlas #377) — instant inline feedback in the builder.
 * Mirrors the authoritative server rules in apps/api/app/services/pipeline_validation.py (keep the
 * two in sync). Covers structural + agent checks; the server additionally checks effective
 * capabilities (which need role resolution) and is the gate a run must pass.
 *
 * Returns issues: { level: 'error' | 'warning', code, message, nodeId? }. 'error' would block a run.
 */

export interface PipelineIssue {
  level: 'error' | 'warning';
  code: string;
  message: string;
  nodeId?: string;
}

export interface AgentInfo {
  key: string;
  display_name: string;
  enabled: boolean;
  runtime: string;
}

interface GNode { id: string; data?: { kind?: string; agentKey?: string; connectionId?: string; actionName?: string } }
interface GEdge { source: string; target: string }

export function validatePipeline(
  nodes: GNode[],
  edges: GEdge[],
  agentsByKey: Record<string, AgentInfo>,
): PipelineIssue[] {
  const issues: PipelineIssue[] = [];
  if (!nodes || nodes.length === 0) {
    return [{ level: 'warning', code: 'empty', message: 'The pipeline has no nodes yet.' }];
  }

  const nodeIds = new Set<string>();
  for (const n of nodes) {
    if (!n.id) { issues.push({ level: 'error', code: 'node_no_id', message: 'A node is missing an id.' }); continue; }
    if (nodeIds.has(n.id)) issues.push({ level: 'error', code: 'duplicate_node', message: 'Duplicate node id.', nodeId: n.id });
    nodeIds.add(n.id);

    const data = n.data ?? {};
    if ((data.kind ?? 'agent') === 'connector') {
      if (!data.connectionId) issues.push({ level: 'error', code: 'connector_no_connection', message: 'Connector node has no connection selected.', nodeId: n.id });
      if (!(data.actionName ?? '').trim()) issues.push({ level: 'error', code: 'connector_no_action', message: 'Connector node has no action selected.', nodeId: n.id });
      continue;
    }

    const akey = data.agentKey;
    const agent = akey ? agentsByKey[akey] : undefined;
    if (!agent) { issues.push({ level: 'error', code: 'unknown_agent', message: 'Node references an agent that no longer exists.', nodeId: n.id }); continue; }
    if (!agent.enabled) issues.push({ level: 'warning', code: 'agent_disabled', message: `Agent “${agent.display_name}” is disabled.`, nodeId: n.id });
    if (agent.runtime === 'langgraph') issues.push({ level: 'warning', code: 'runtime_unavailable', message: 'The LangGraph runtime is not available yet (scaffold).', nodeId: n.id });
  }

  // Adjacency + degrees; flag dangling + self-loops.
  const adj = new Map<string, string[]>();
  const indeg = new Map<string, number>();
  nodeIds.forEach((id) => { adj.set(id, []); indeg.set(id, 0); });
  for (const e of edges || []) {
    if (!nodeIds.has(e.source) || !nodeIds.has(e.target)) { issues.push({ level: 'error', code: 'dangling_edge', message: "An edge points at a node that doesn't exist." }); continue; }
    if (e.source === e.target) { issues.push({ level: 'error', code: 'self_loop', message: 'A node connects to itself.', nodeId: e.source }); continue; }
    adj.get(e.source)!.push(e.target);
    indeg.set(e.target, (indeg.get(e.target) || 0) + 1);
  }

  // Cycle detection (DFS colouring).
  const WHITE = 0, GRAY = 1, BLACK = 2;
  const color = new Map<string, number>();
  nodeIds.forEach((id) => color.set(id, WHITE));
  let hasCycle = false;
  const visit = (u: string) => {
    color.set(u, GRAY);
    for (const v of adj.get(u)!) {
      if (color.get(v) === GRAY) hasCycle = true;
      else if (color.get(v) === WHITE) visit(v);
    }
    color.set(u, BLACK);
  };
  nodeIds.forEach((id) => { if (color.get(id) === WHITE) visit(id); });
  if (hasCycle) issues.push({ level: 'error', code: 'cycle', message: 'The pipeline has a cycle — it must be a directed acyclic graph.' });

  // Start nodes + reachability.
  const starts = [...nodeIds].filter((id) => (indeg.get(id) || 0) === 0);
  if (starts.length === 0 && !hasCycle) {
    issues.push({ level: 'error', code: 'no_start', message: 'No start node — every node has an incoming edge.' });
  } else if (starts.length > 0) {
    const seen = new Set(starts);
    const stack = [...starts];
    while (stack.length) {
      const u = stack.pop()!;
      for (const v of adj.get(u)!) if (!seen.has(v)) { seen.add(v); stack.push(v); }
    }
    nodeIds.forEach((id) => { if (!seen.has(id)) issues.push({ level: 'warning', code: 'unreachable', message: "This node isn't reachable from a start node.", nodeId: id }); });
  }

  return issues;
}
