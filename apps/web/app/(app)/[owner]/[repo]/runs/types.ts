// Shared types for the Runs inspector (nhi.7.x)

export interface RunBead {
  issue_number?: number | null;
  bead_external_ref?: string | null;
  [key: string]: unknown;
}

export interface Run {
  run_id: string;
  session_id?: string | null;
  agent_name?: string | null;
  model?: string | null;
  status?: string | null;
  started_at?: string | null;
  ended_at?: string | null;
  outcome?: string | null;
  total_tokens?: number | null;
  total_cost?: number | null;
  event_count?: number | null;
  /** Turns-per-run: max(turn_index)+1 over the run's events (atlas #234). */
  turns?: number | null;
  beads?: RunBead[];
  /** True when the run reported work but no task (no issue / bead) — an orphan run. */
  unlinked?: boolean | null;
}

export interface RunsResponse {
  runs: Run[];
  total: number;
}

export interface RunEvent {
  id: string;
  seq: number;
  parent_event_id?: string | null;
  type?: string | null;
  role?: string | null;
  tool_name?: string | null;
  payload?: unknown;
  preview?: string | null;
  has_blob?: boolean;
  is_error?: boolean;
  tokens?: number | null;
  duration_ms?: number | null;
  /** Reasoning turn this event belongs to (for optional turn grouping). */
  turn_index?: number | null;
  created_at?: string | null;
}

export interface RunEventsResponse {
  events: RunEvent[];
  total: number;
}

export interface RunEventBlobResponse {
  content: unknown;
}

// A RunEvent with its nested children, derived from parent_event_id.
export interface EventNode extends RunEvent {
  children: EventNode[];
}

// ── Run diff (nhi.10) ─────────────────────────────────────────────────────────
// Mirrors GET /api/v1/runs/diff?run_a=&run_b= (api/run_analysis.diff_runs).
export type DiffStatus = 'same' | 'changed' | 'only_a' | 'only_b';

export interface DiffStep {
  status: DiffStatus;
  a: RunEvent | null;
  b: RunEvent | null;
}

export interface DiffSummary {
  same: number;
  changed: number;
  only_a: number;
  only_b: number;
  files_touched_a: string[];
  files_touched_b: string[];
  outcome_a?: string | null;
  outcome_b?: string | null;
}

export interface RunDiffResponse {
  run_a: string;
  run_b: string;
  steps: DiffStep[];
  summary: DiffSummary;
}

// ── Event annotations (nhi.10) ────────────────────────────────────────────────
// Mirrors GET/POST /api/v1/runs/{runId}/events/{eventId}/annotations.
export interface EventAnnotation {
  id: string;
  event_id: string;
  author_id?: string | null;
  author_name?: string | null;
  body: string;
  created_at?: string | null;
}

export interface EventAnnotationsResponse {
  run_id: string;
  event_id: string;
  annotations: EventAnnotation[];
  total: number;
}

/**
 * Build a forest of events from a flat ordered list using parent_event_id.
 * Top-level events (no parent, or a parent not present in the list) are roots.
 * Order is preserved by seq within each level.
 */
export function buildEventTree(events: RunEvent[]): EventNode[] {
  const byId = new Map<string, EventNode>();
  for (const e of events) {
    byId.set(e.id, { ...e, children: [] });
  }
  const roots: EventNode[] = [];
  for (const e of events) {
    const node = byId.get(e.id)!;
    const parentId = e.parent_event_id;
    if (parentId && byId.has(parentId)) {
      byId.get(parentId)!.children.push(node);
    } else {
      roots.push(node);
    }
  }
  const bySeq = (a: EventNode, b: EventNode) => (a.seq ?? 0) - (b.seq ?? 0);
  const sortRec = (nodes: EventNode[]) => {
    nodes.sort(bySeq);
    for (const n of nodes) sortRec(n.children);
  };
  sortRec(roots);
  return roots;
}
