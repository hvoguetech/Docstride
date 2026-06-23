// Shared types for the Rework diagnostics UI (nhi.15.4).
//
// These mirror the backend payloads from apps/api/app/api/rework.py. The whole
// point of this feature is to make the Postgres-vs-Dolt boundary legible:
//   - Postgres telemetry answers "what did the agent do each time" (hotspots,
//     attempts, attempt-diff repeated/divergent actions, blocker trail).
//   - Dolt versioning answers "how did the spec change between attempts"
//     (spec-churn dolt_diff over per-attempt snapshot hashes).
//
// Caveat: reopen_count (on hotspots + detail) is the one detection-side field NOT
// sourced from Postgres — it is derived from the DOLT activity log and degrades to
// 0 when Dolt is unavailable, so treat a 0 as "no reopens observed", not "proven 0".

// ---- GET /repos/{owner}/{repo}/rework -------------------------------------

export interface ReworkHotspot {
  issue_number: number;
  title: string;
  attempt_count: number;
  distinct_agents: number;
  last_outcome: string | null;
  blocker_count: number;
  reopen_count: number; // Dolt-sourced soft signal; 0 may mean "Dolt unavailable".
  is_hotspot?: boolean;
}

export interface ReworkHotspotsResponse {
  hotspots: ReworkHotspot[];
  total: number;
}

// ---- GET /repos/{owner}/{repo}/rework/{issue_number} ----------------------

export interface ReworkAttempt {
  run_id: string;
  agent_name: string | null;
  status: string | null;
  outcome: string | null;
  started_at: string | null;
  ended_at: string | null;
  event_count: number;
  error_count: number;
}

export interface BlockerTrailEntry {
  reason: string | null;
  created_at: string | null;
}

export interface ReworkDetailResponse {
  issue_number: number;
  title: string;
  attempts: ReworkAttempt[];
  blocker_trail: BlockerTrailEntry[];
  attempt_count: number;
  blocker_count: number;
  reopen_count: number; // Dolt-sourced soft signal; 0 may mean "Dolt unavailable".
}

// ---- GET .../{issue_number}/attempt-diff?run_a=&run_b= --------------------

export interface RepeatedAction {
  signature: string;
  tool_name: string | null;
  run_a_count: number;
  run_b_count: number;
  // true when the same action errored in BOTH runs — the "stuck in a loop"
  // smoking gun.
  repeated_failure: boolean;
}

export interface DivergentAction {
  signature: string;
  tool_name: string | null;
  present_in: 'run_a' | 'run_b';
  count: number;
}

export interface AttemptDiffResponse {
  run_a: string;
  run_b: string;
  repeated_actions: RepeatedAction[];
  divergent: DivergentAction[];
  summary: {
    run_a_events: number;
    run_b_events: number;
    repeated: number;
    repeated_failures: number;
    divergent: number;
  };
}

// ---- GET .../{issue_number}/spec-churn?from_run=&to_run= ------------------

export interface SpecChange {
  field: string;
  diff: string;
  truncated: boolean;
}

export interface SpecChurnAvailable {
  available: true;
  from_revision: string;
  to_revision: string;
  changes: SpecChange[];
}

export interface SpecChurnUnavailable {
  available: false;
  reason: string;
}

export type SpecChurnResponse = SpecChurnAvailable | SpecChurnUnavailable;
