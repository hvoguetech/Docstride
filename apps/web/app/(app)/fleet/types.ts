// Shared types + helpers for the Fleet dashboard (nhi.12).
//
// Mirrors GET /api/v1/fleet (apps/api/app/api/fleet.py :: _fleet_snapshot) and
// POST /api/v1/fleet/force-release-lock.

export interface FleetRun {
  run_id: string;
  /** Session this run belongs to — the grouping key for the dashboard tree. */
  session_id?: string | null;
  /** Repository id (grouping key); repo slug is in `repo`. */
  repository_id?: string | null;
  /** Run lifecycle status: 'running' | 'waiting' (paused for a human) | ... */
  status?: string | null;
  /** Paused awaiting a human decision (report_blocker) — NOT stale/idle. */
  waiting?: boolean;
  agent_name?: string | null;
  model?: string | null;
  started_at?: string | null;
  run_age_seconds?: number | null;
  /** Seconds since the agent's last heartbeat/event. Past heartbeat_timeout_seconds ⇒ idle. */
  last_seen_seconds?: number | null;
  issue_number?: number | null;
  issue_title?: string | null;
  /** "owner/name" slug for the issue's repository, or null. */
  repo?: string | null;
  assigned_section?: string | null;
  issue_locked: boolean;
  lock_age_seconds?: number | null;
  lock_reason?: string | null;
  stuck: boolean;
}

/** A running run the server couldn't attribute to any repo (no issue, no repository_id).
 *  Only the caller's own are ever returned. */
export interface UnattributedRun {
  run_id: string;
  agent_name?: string | null;
  model?: string | null;
  session_id?: string | null;
  started_at?: string | null;
  run_age_seconds?: number | null;
  last_seen_seconds?: number | null;
}

export interface FleetSummary {
  active_runs: number;
  /** Runs paused awaiting a human decision (not stale). */
  waiting?: number;
  in_progress: number;
  blocked: number;
  stuck: number;
  /** Caller's own running runs with no attribution at all (== unattributed.length). */
  unlinked_runs?: number;
}

export interface FleetResponse {
  runs: FleetRun[];
  /** Caller's own running runs with no repo attribution — surfaced so they aren't invisible. */
  unattributed?: UnattributedRun[];
  summary: FleetSummary;
  stuck_ttl_seconds: number;
  /** A run idle longer than this (no heartbeat/event) is shown as "idle"; the reaper
   *  then flips it to "stale" and it drops off this list. */
  heartbeat_timeout_seconds?: number;
  as_of: string;
}

/** True when a running agent hasn't been heard from within the heartbeat window. */
export function isIdle(run: FleetRun, timeoutSeconds?: number): boolean {
  if (run.last_seen_seconds == null || !timeoutSeconds) return false;
  return run.last_seen_seconds > timeoutSeconds;
}

/** Group fleet runs by repository slug (the dashboard tree's top level). Runs with no
 *  repo slug fall under "(unknown)". Group + run order follows the server's ordering. */
export function groupRunsByRepo(
  runs: FleetRun[],
): { repo: string; runs: FleetRun[] }[] {
  const order: string[] = [];
  const byRepo = new Map<string, FleetRun[]>();
  for (const run of runs) {
    const key = run.repo || '(unknown)';
    if (!byRepo.has(key)) {
      byRepo.set(key, []);
      order.push(key);
    }
    byRepo.get(key)!.push(run);
  }
  return order.map((repo) => ({ repo, runs: byRepo.get(repo)! }));
}

export interface ForceReleaseLockRequest {
  issue_number: number;
  owner: string;
  repo: string;
  reason?: string;
}

export interface ForceReleaseLockResponse {
  issue_number: number;
  is_locked: boolean;
  locked_by_id?: string | null;
  locked_at?: string | null;
  lock_reason?: string | null;
  released_by: string;
}

/** Split an "owner/name" repo slug into its parts. Returns null if malformed. */
export function splitRepoSlug(
  slug?: string | null,
): { owner: string; repo: string } | null {
  if (!slug) return null;
  const idx = slug.indexOf('/');
  if (idx <= 0 || idx === slug.length - 1) return null;
  return { owner: slug.slice(0, idx), repo: slug.slice(idx + 1) };
}

/**
 * Humanize an age expressed in seconds (server-computed, so no clock-skew math).
 * Returns "—" when null/undefined.
 */
export function formatAge(seconds?: number | null): string {
  if (seconds == null || Number.isNaN(seconds)) return '—';
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  const remM = m % 60;
  if (h < 24) return remM > 0 ? `${h}h ${remM}m` : `${h}h`;
  const d = Math.floor(h / 24);
  const remH = h % 24;
  return remH > 0 ? `${d}d ${remH}h` : `${d}d`;
}
