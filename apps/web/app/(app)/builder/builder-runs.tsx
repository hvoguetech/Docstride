'use client';

/**
 * Builder — Runs tab (right pane). Shows the active project's runs inline (agent, status, linked
 * issues, time) so you can watch spec/plan/build runs progress without leaving the Builder. Each
 * row expands to a compact live timeline (polled) — no navigation to /runs. Reuses the runs
 * inspector's RunStatusBadge + shared types.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { RunStatusBadge } from '../[owner]/[repo]/runs/run-helpers';
import type { Run, RunsResponse, RunEvent, RunEventsResponse } from '../[owner]/[repo]/runs/types';
import { Activity, ChevronDown, ChevronRight, Loader2 } from 'lucide-react';

const TERMINAL = new Set(['completed', 'failed', 'aborted', 'cancelled', 'error']);

function timeAgo(iso?: string | null): string {
  if (!iso) return '';
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return '';
  const s = Math.max(0, Math.floor((Date.now() - t) / 1000));
  if (s < 60) return `${s}s ago`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.floor(h / 24)}d ago`;
}

export function BuilderRuns({ owner, repo, docId }: { owner: string; repo: string; docId?: string }) {
  const [runs, setRuns] = useState<Run[]>([]);
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [epicNumber, setEpicNumber] = useState<number | null>(null);

  // Spec-wise scope: resolve the active spec → its epic (the run-scope root). Runs = the epic subtree.
  useEffect(() => {
    if (!docId || !owner || !repo) { setEpicNumber(null); return; }
    let cancelled = false;
    apiFetch<{ number: number; type?: string }[]>(
      `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${docId}/issues`)
      .then((issues) => {
        if (cancelled) return;
        const epic = (Array.isArray(issues) ? issues : []).find((i) => i.type === 'epic');
        setEpicNumber(epic ? epic.number : null);
      })
      .catch(() => { if (!cancelled) setEpicNumber(null); });
    return () => { cancelled = true; };
  }, [owner, repo, docId]);

  const load = useCallback(async () => {
    if (!owner || !repo || epicNumber == null) { setRuns([]); setLoading(false); return; }
    try {
      const res = await apiFetch<RunsResponse>(
        `/runs?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}&epic_number=${epicNumber}&limit=25`,
      );
      setRuns(Array.isArray(res?.runs) ? res.runs : []);
    } catch {
      setRuns([]);
    } finally {
      setLoading(false);
    }
  }, [owner, repo, epicNumber]);

  // Poll so in-flight runs update live without leaving the Builder.
  useEffect(() => {
    setLoading(true);
    load();
    const id = setInterval(load, 5000);
    return () => clearInterval(id);
  }, [load]);

  if (!docId) {
    return (
      <p className="rounded-lg border border-dashed p-6 text-xs text-muted-foreground">
        Select or create a spec — its runs (the epic and its stories’ builds) show here.
      </p>
    );
  }

  return (
    <div className="space-y-2 text-sm">
      <div className="flex items-center gap-1.5 font-semibold">
        <Activity className="h-4 w-4" /> Runs
        <span className="text-xs font-normal text-muted-foreground">({runs.length})</span>
        {loading && <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
      </div>

      {!loading && runs.length === 0 ? (
        <div className="rounded-lg border border-dashed p-6 text-xs text-muted-foreground">
          No runs yet for this spec. Run Plan or start a build — the epic and its stories’ runs stream here.
        </div>
      ) : (
        <div className="divide-y rounded-lg border">
          {runs.map((r) => {
            const issues = (r.beads || [])
              .map((b) => b.issue_number)
              .filter((n): n is number => typeof n === 'number');
            const open = expanded === r.run_id;
            return (
              <div key={r.run_id}>
                <button
                  type="button"
                  onClick={() => setExpanded(open ? null : r.run_id)}
                  className="flex w-full items-center gap-2 px-2.5 py-2 text-left hover:bg-muted"
                >
                  {open ? (
                    <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  ) : (
                    <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  )}
                  <span className="min-w-0 flex-1 truncate text-xs font-medium">{r.agent_name || 'agent'}</span>
                  {issues.length > 0 && (
                    <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                      {issues.map((n) => `#${n}`).join(' ')}
                    </span>
                  )}
                  <span className="shrink-0 text-[10px] text-muted-foreground">{timeAgo(r.started_at)}</span>
                  <RunStatusBadge status={r.status} />
                </button>
                {open && <RunInline runId={r.run_id} status={r.status} />}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function RunInline({ runId, status }: { runId: string; status?: string | null }) {
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch<RunEventsResponse>(`/runs/${runId}/events?limit=200`);
      setEvents(Array.isArray(res?.events) ? res.events : []);
    } catch {
      setEvents([]);
    } finally {
      setLoading(false);
    }
  }, [runId]);

  // Refetch while the run is still going; stop once it's terminal.
  useEffect(() => {
    setLoading(true);
    load();
    if (!status || !TERMINAL.has(status)) {
      const id = setInterval(load, 3000);
      return () => clearInterval(id);
    }
  }, [load, status]);

  if (loading && events.length === 0) {
    return <div className="border-t bg-muted/20 px-3 py-2 text-xs text-muted-foreground">Loading…</div>;
  }
  if (events.length === 0) {
    return <div className="border-t bg-muted/20 px-3 py-2 text-xs text-muted-foreground">No events yet.</div>;
  }
  return (
    <div className="max-h-64 space-y-1 overflow-y-auto border-t bg-muted/20 px-3 py-2">
      {events.map((e) => (
        <div
          key={e.id}
          className={cn(
            'text-xs',
            e.type === 'thinking'
              ? 'italic text-muted-foreground'
              : e.is_error
                ? 'text-red-600'
                : 'text-foreground',
          )}
        >
          {e.tool_name && (
            <span className="mr-1 rounded bg-muted px-1 font-mono text-[10px]">{e.tool_name}</span>
          )}
          {(e.preview || e.type || '').slice(0, 500)}
        </div>
      ))}
    </div>
  );
}
