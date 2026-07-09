'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  Activity,
  Loader2,
  AlertTriangle,
  ChevronRight,
  ChevronDown,
  Hash,
  Layers,
  GitCompare,
  Check,
} from 'lucide-react';
import type { RunsResponse } from './types';
import { RunStatusBadge, formatDateTime, issueNumbers } from './run-helpers';
import { RunAgentDialog } from './run-agent-dialog';

const PAGE_LIMIT = 50;

export default function RunsListPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const { owner, repo } = params;
  const router = useRouter();

  const [statusFilter, setStatusFilter] = useState('');
  const [sessionFilter, setSessionFilter] = useState('');

  // Compare mode (nhi.10): toggle to select exactly two runs and launch a diff.
  const [compareMode, setCompareMode] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);

  const toggleSelect = (runId: string) => {
    setSelected((prev) => {
      if (prev.includes(runId)) return prev.filter((id) => id !== runId);
      // Keep at most two; oldest selection drops off.
      return [...prev, runId].slice(-2);
    });
  };

  const launchDiff = () => {
    if (selected.length !== 2) return;
    const qs = new URLSearchParams({ run_a: selected[0], run_b: selected[1] });
    router.push(`/${owner}/${repo}/runs/diff?${qs.toString()}`);
  };

  const query = new URLSearchParams();
  if (sessionFilter.trim()) query.set('session_id', sessionFilter.trim());
  if (statusFilter.trim()) query.set('status', statusFilter.trim());
  // Scope the (otherwise global) runs list to this repo so it shows only this repo's
  // runs + the caller's own orphans, not other tenants' runs.
  query.set('owner', owner);
  query.set('repo', repo);
  query.set('limit', String(PAGE_LIMIT));
  const qs = query.toString();

  const { data, isLoading, isError, error, refetch, isFetching } =
    useQuery<RunsResponse>({
      queryKey: ['runs', owner, repo, statusFilter, sessionFilter],
      queryFn: () => apiFetch<RunsResponse>(`/runs?${qs}`),
    });

  const runs = data?.runs ?? [];
  const [groupBy, setGroupBy] = useState<'none' | 'session' | 'task'>('none');
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());

  // Group runs into sections with rolled-up insights (run count, tokens, cost, and — for
  // sessions — the issues worked on). All fields are already on each run; this only
  // aggregates. Toggle: none / session / task. (#222 sibling)
  type RunItem = (typeof runs)[number];
  const sections: { key: string; label: string; sub?: string; runs: RunItem[] }[] = (() => {
    if (groupBy === 'none') return [{ key: 'all', label: '', runs }];
    const order: string[] = [];
    const grouped = new Map<string, RunItem[]>();
    const push = (k: string, r: RunItem) => {
      if (!grouped.has(k)) { grouped.set(k, []); order.push(k); }
      grouped.get(k)!.push(r);
    };
    if (groupBy === 'session') {
      for (const r of runs) push(r.session_id || '(no session)', r);
    } else {
      for (const r of runs) {
        const nums = Array.from(new Set(issueNumbers(r.beads)));
        if (nums.length) nums.forEach((n) => push(`#${n}`, r));
        else push('(no task)', r);
      }
    }
    return order.map((k) => {
      const rs = grouped.get(k)!;
      const tokens = rs.reduce((s, r) => s + (r.total_tokens || 0), 0);
      const cost = rs.reduce((s, r) => s + (r.total_cost || 0), 0);
      const runWord = `${rs.length} run${rs.length === 1 ? '' : 's'}`;
      const tokStr = `${tokens.toLocaleString()} tok`;
      const costStr = cost ? ` · $${cost.toFixed(2)}` : '';
      if (groupBy === 'session') {
        const issues = Array.from(new Set(rs.flatMap((r) => issueNumbers(r.beads)))).sort((a, b) => a - b);
        const issueStr = issues.length ? `issues ${issues.map((n) => `#${n}`).join(' ')}` : 'no task';
        return {
          key: k,
          label: k === '(no session)' ? 'No session' : `Session ${k.slice(0, 12)}`,
          sub: `${runWord} · ${issueStr} · ${tokStr}${costStr}`,
          runs: rs,
        };
      }
      return {
        key: k,
        label: k === '(no task)' ? 'No task' : `Task ${k}`,
        sub: `${runWord} · ${tokStr}${costStr}`,
        runs: rs,
      };
    });
  })();

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold">
            <Activity className="h-6 w-6" />
            Runs
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Recent agent runs. Select a run to inspect its event timeline.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <RunAgentDialog owner={owner} repo={repo} />
          <Button
            variant={compareMode ? 'secondary' : 'outline'}
            size="sm"
            className="gap-1.5"
            onClick={() => {
              setCompareMode((v) => !v);
              setSelected([]);
            }}
          >
            <GitCompare className="h-4 w-4" />
            {compareMode ? 'Cancel compare' : 'Compare runs'}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => refetch()}
            disabled={isFetching}
          >
            {isFetching ? <Loader2 className="h-4 w-4 animate-spin" /> : '↻'}
          </Button>
        </div>
      </div>

      {/* Compare action bar */}
      {compareMode && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-primary/40 bg-primary/5 px-4 py-3">
          <p className="text-sm text-muted-foreground">
            {selected.length === 0
              ? 'Select two runs to diff their timelines.'
              : selected.length === 1
              ? 'Select one more run.'
              : 'Two runs selected.'}
          </p>
          <Button
            size="sm"
            className="gap-1.5"
            disabled={selected.length !== 2}
            onClick={launchDiff}
          >
            <GitCompare className="h-4 w-4" />
            Diff selected
          </Button>
        </div>
      )}

      {/* Filters */}
      <Card>
        <CardContent className="flex flex-wrap items-end gap-3 pt-6">
          <div className="space-y-1.5">
            <label htmlFor="status" className="text-xs font-medium">
              Status
            </label>
            <Input
              id="status"
              placeholder="e.g. running, succeeded"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="h-9 w-48"
            />
          </div>
          <div className="space-y-1.5">
            <label htmlFor="session" className="text-xs font-medium">
              Session ID
            </label>
            <Input
              id="session"
              placeholder="filter by session"
              value={sessionFilter}
              onChange={(e) => setSessionFilter(e.target.value)}
              className="h-9 w-64"
            />
          </div>
          {(statusFilter || sessionFilter) && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setStatusFilter('');
                setSessionFilter('');
              }}
            >
              Clear
            </Button>
          )}
        </CardContent>
      </Card>

      {/* Loading */}
      {isLoading && (
        <div className="flex items-center justify-center py-16 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" />
          Loading runs…
        </div>
      )}

      {/* Error */}
      {isError && (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {(error as Error)?.message || 'Failed to load runs'}
        </div>
      )}

      {/* Empty */}
      {!isLoading && !isError && runs.length === 0 && (
        <div className="flex flex-col items-center justify-center py-16 text-center">
          <Activity className="mb-4 h-12 w-12 text-muted-foreground/40" />
          <h3 className="text-lg font-medium text-muted-foreground">No runs found</h3>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground/60">
            {statusFilter || sessionFilter
              ? 'No runs match the current filters.'
              : 'Agent runs will appear here once they are recorded.'}
          </p>
        </div>
      )}

      {/* List */}
      {!isLoading && !isError && runs.length > 0 && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            {typeof data?.total === 'number' && (
              <p className="text-xs text-muted-foreground">
                Showing {runs.length} of {data.total} runs
              </p>
            )}
            <div className="flex items-center gap-1">
              <span className="text-xs text-muted-foreground">Group:</span>
              {(['none', 'session', 'task'] as const).map((g) => (
                <Button
                  key={g}
                  size="sm"
                  variant={groupBy === g ? 'default' : 'outline'}
                  className="h-7 px-2 text-xs"
                  onClick={() => setGroupBy(g)}
                >
                  {g === 'none' ? 'Flat' : g === 'session' ? 'By session' : 'By task'}
                </Button>
              ))}
            </div>
          </div>
          {sections.map((section) => {
            const grouped = !!section.label;
            const isOpen = !grouped || !collapsed.has(section.key);
            return (
            <div key={section.key} className="space-y-1">
              {grouped && (
                <button
                  type="button"
                  onClick={() =>
                    setCollapsed((prev) => {
                      const next = new Set(prev);
                      if (next.has(section.key)) next.delete(section.key);
                      else next.add(section.key);
                      return next;
                    })
                  }
                  className="flex w-full flex-wrap items-center gap-x-2 gap-y-0.5 rounded px-1 pt-3 text-left hover:bg-muted/40"
                >
                  {isOpen ? (
                    <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  ) : (
                    <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  )}
                  <h3 className="text-sm font-semibold">{section.label}</h3>
                  {section.sub && (
                    <span className="text-xs text-muted-foreground">{section.sub}</span>
                  )}
                </button>
              )}
              {isOpen && (
                <div className={grouped ? 'space-y-2 border-l border-muted-foreground/20 pl-3' : 'space-y-2'}>
              {section.runs.map((run) => {
                const issues = issueNumbers(run.beads);
                const isSelected = selected.includes(run.run_id);
                const selectIndex = selected.indexOf(run.run_id);

                const inner = (
                  <Card
                    className={`transition-colors ${
                      compareMode && isSelected
                        ? 'border-primary ring-1 ring-primary/40'
                        : 'hover:border-primary/50 hover:bg-accent/40'
                    }`}
                  >
                    <CardContent className="flex items-center gap-4 py-3">
                      {compareMode && (
                        <span
                          className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full border text-[10px] font-semibold ${
                            isSelected
                              ? 'border-primary bg-primary text-primary-foreground'
                              : 'border-muted-foreground/40 text-transparent'
                          }`}
                        >
                          {isSelected ? (selectIndex === 0 ? 'A' : 'B') : <Check className="h-3 w-3" />}
                        </span>
                      )}
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold">
                            {run.agent_name || 'Unknown agent'}
                          </span>
                          {run.model && (
                            <Badge variant="secondary" className="text-[10px] font-mono">
                              {run.model}
                            </Badge>
                          )}
                          <RunStatusBadge status={run.status} />
                          {run.unlinked && (
                            <Badge
                              variant="outline"
                              className="gap-1 border-amber-300 text-[10px] text-amber-600"
                              title="This run reported work but is not linked to any task (issue/task)"
                            >
                              no task
                            </Badge>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
                          <span>{formatDateTime(run.started_at)}</span>
                          <span className="flex items-center gap-1">
                            <Layers className="h-3 w-3" />
                            {run.event_count ?? 0} events
                          </span>
                          {run.total_tokens != null && run.total_tokens > 0 && (
                            <span title="Tokens consumed by this run">
                              {run.total_tokens.toLocaleString()} tok
                              {run.total_cost ? ` · $${run.total_cost.toFixed(2)}` : ''}
                            </span>
                          )}
                          {run.outcome && <span>outcome: {run.outcome}</span>}
                          {issues.length > 0 && (
                            <span className="flex items-center gap-1">
                              <Hash className="h-3 w-3" />
                              {issues.map((n) => `#${n}`).join(', ')}
                            </span>
                          )}
                        </div>
                      </div>
                      {!compareMode && (
                        <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />
                      )}
                    </CardContent>
                  </Card>
                );

                return compareMode ? (
                  <button
                    key={run.run_id}
                    type="button"
                    onClick={() => toggleSelect(run.run_id)}
                    className="block w-full text-left"
                  >
                    {inner}
                  </button>
                ) : (
                  <Link
                    key={run.run_id}
                    href={`/${owner}/${repo}/runs/${run.run_id}`}
                    className="block"
                  >
                    {inner}
                  </Link>
                );
              })}
                </div>
              )}
            </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
