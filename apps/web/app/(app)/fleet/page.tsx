'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { buildEventTree, type RunEvent, type RunEventsResponse } from '../[owner]/[repo]/runs/types';
import { EventStep } from '../[owner]/[repo]/runs/event-step';
import {
  Activity,
  AlertTriangle,
  Bot,
  Clock,
  Cpu,
  ExternalLink,
  FileText,
  Loader2,
  Lock,
  ShieldAlert,
  Unlink,
  Unlock,
  Workflow,
  ChevronRight,
  ChevronDown,
} from 'lucide-react';
import {
  formatAge,
  isIdle,
  groupRunsByRepo,
  splitRepoSlug,
  type FleetResponse,
  type FleetRun,
  type UnattributedRun,
} from './types';
import { useFleetStream } from './use-fleet-stream';
import { ForceReleaseDialog } from './force-release-dialog';

const FLEET_QUERY_KEY = ['fleet'] as const;

// Pulsing "LIVE" pill, shown while the SSE stream is attached. Mirrors the run
// inspector's LiveIndicator (nhi.5) for visual consistency.
function LiveIndicator() {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-emerald-600 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-400">
      <span className="relative flex h-2 w-2">
        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-500 opacity-75" />
        <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-500" />
      </span>
      Live
    </span>
  );
}

function StuckBadge() {
  return (
    <Badge
      variant="outline"
      className="gap-1 border-red-400 bg-red-50 text-[10px] font-semibold uppercase tracking-wide text-red-600 dark:border-red-700 dark:bg-red-950 dark:text-red-400"
    >
      <ShieldAlert className="h-3 w-3" />
      Stuck
    </Badge>
  );
}

function SummaryStat({
  icon: Icon,
  label,
  value,
  tone = 'default',
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: number;
  tone?: 'default' | 'warn' | 'danger';
}) {
  const toneClass =
    tone === 'danger'
      ? 'text-red-600 dark:text-red-400'
      : tone === 'warn'
      ? 'text-amber-600 dark:text-amber-400'
      : 'text-foreground';
  return (
    <Card>
      <CardContent className="flex items-center gap-3 py-4">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-muted">
          <Icon className={`h-5 w-5 ${toneClass}`} />
        </div>
        <div className="min-w-0">
          <div className={`text-2xl font-bold leading-none ${toneClass}`}>
            {value}
          </div>
          <div className="mt-1 text-xs uppercase tracking-wide text-muted-foreground">
            {label}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function MetaCell({
  icon: Icon,
  children,
}: {
  icon: React.ComponentType<{ className?: string }>;
  children: React.ReactNode;
}) {
  return (
    <span className="flex items-center gap-1 text-xs text-muted-foreground">
      <Icon className="h-3 w-3 shrink-0" />
      {children}
    </span>
  );
}

function AgentRow({
  run,
  onForceRelease,
  heartbeatTimeout,
}: {
  run: FleetRun;
  onForceRelease: (run: FleetRun) => void;
  heartbeatTimeout?: number;
}) {
  const waiting = !!run.waiting;
  // A run paused for a human decision isn't "idle/maybe-dead" — surface it distinctly.
  const idle = !waiting && isIdle(run, heartbeatTimeout);
  const [expanded, setExpanded] = useState(false);
  const parts = splitRepoSlug(run.repo);
  const issueHref =
    parts && run.issue_number != null
      ? `/${parts.owner}/${parts.repo}/issues/${run.issue_number}`
      : null;
  const runHref =
    parts != null
      ? `/${parts.owner}/${parts.repo}/runs/${run.run_id}`
      : null;

  return (
    <Card className={run.stuck ? 'border-red-300 dark:border-red-800' : waiting ? 'border-blue-300 dark:border-blue-800' : idle ? 'border-amber-300 dark:border-amber-800' : undefined}>
      <CardContent className="flex flex-col gap-3 py-3 lg:flex-row lg:items-center lg:gap-4">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="shrink-0 text-muted-foreground hover:text-foreground"
          title={expanded ? 'Hide tool calls' : 'Show tool calls'}
          aria-expanded={expanded}
        >
          {expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
        </button>
        {/* Agent + model */}
        <div className="min-w-0 lg:w-48 lg:shrink-0">
          <div className="flex items-center gap-2">
            <Bot className="h-4 w-4 shrink-0 text-muted-foreground" />
            <span className="truncate font-semibold">
              {run.agent_name || 'Unknown agent'}
            </span>
            {run.stuck && <StuckBadge />}
            {waiting && (
              <Badge variant="outline" className="border-blue-400 text-[10px] text-blue-600 dark:text-blue-300">
                Waiting for input
              </Badge>
            )}
          </div>
          {run.model && (
            <Badge
              variant="secondary"
              className="mt-1 text-[10px] font-mono"
            >
              <Cpu className="mr-1 h-3 w-3" />
              {run.model}
            </Badge>
          )}
        </div>

        {/* Current issue + section */}
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-1.5 text-sm">
            {run.issue_number != null ? (
              issueHref ? (
                <Link
                  href={issueHref}
                  className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
                >
                  #{run.issue_number}
                  <span className="font-normal text-foreground">
                    {run.issue_title || 'Untitled issue'}
                  </span>
                </Link>
              ) : (
                <span className="font-medium">
                  #{run.issue_number}{' '}
                  <span className="font-normal text-foreground">
                    {run.issue_title || 'Untitled issue'}
                  </span>
                </span>
              )
            ) : (
              <span className="text-muted-foreground">No bound issue</span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            {run.repo && <MetaCell icon={Workflow}>{run.repo}</MetaCell>}
            {run.assigned_section && (
              <MetaCell icon={FileText}>{run.assigned_section}</MetaCell>
            )}
          </div>
        </div>

        {/* Ages + liveness */}
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 lg:w-44 lg:shrink-0 lg:flex-col lg:items-start lg:gap-1">
          <MetaCell icon={Clock}>run {formatAge(run.run_age_seconds)}</MetaCell>
          {run.last_seen_seconds != null && (
            <MetaCell icon={Activity}>
              <span
                className={waiting ? 'text-blue-600 dark:text-blue-300' : idle ? 'text-amber-600 dark:text-amber-400' : ''}
                title={waiting ? 'Paused awaiting a human decision (report_blocker) — not stale' : idle ? 'No heartbeat/event within the liveness window — may be dead (will be marked stale)' : 'Last heartbeat/event from the agent'}
              >
                {waiting
                  ? `paused ${formatAge(run.last_seen_seconds)}`
                  : `seen ${formatAge(run.last_seen_seconds)} ago${idle ? ' · idle' : ''}`}
              </span>
            </MetaCell>
          )}
          {run.issue_locked ? (
            <MetaCell icon={Lock}>
              <span className={run.stuck ? 'text-red-600 dark:text-red-400' : ''}>
                lock {formatAge(run.lock_age_seconds)}
              </span>
            </MetaCell>
          ) : (
            <MetaCell icon={Unlock}>unlocked</MetaCell>
          )}
        </div>

        {/* Actions */}
        <div className="flex shrink-0 items-center gap-2">
          {runHref && (
            <Button variant="ghost" size="sm" className="gap-1.5" asChild>
              <Link href={runHref}>
                <ExternalLink className="h-3.5 w-3.5" />
                Inspect
              </Link>
            </Button>
          )}
          {run.stuck && (
            <Button
              variant="destructive"
              size="sm"
              className="gap-1.5"
              onClick={() => onForceRelease(run)}
              disabled={run.issue_number == null || !parts}
              title={
                run.issue_number == null || !parts
                  ? 'Missing repository/issue for this run'
                  : 'Force release the claim-lock'
              }
            >
              <Unlock className="h-3.5 w-3.5" />
              Force release lock
            </Button>
          )}
        </div>
      </CardContent>
      {expanded && (
        <div className="border-t px-4 py-3">
          <InlineRunEvents runId={run.run_id} />
        </div>
      )}
    </Card>
  );
}

// #226: inline tool-call/activity tree for a run, fetched on expand. Reuses the run
// detail page's buildEventTree + EventStep so we don't duplicate the timeline rendering.
function InlineRunEvents({ runId }: { runId: string }) {
  const [events, setEvents] = useState<RunEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setEvents(null);
    setError(null);
    apiFetch<RunEventsResponse>(`/runs/${runId}/events?limit=500`)
      .then((r) => {
        if (!cancelled) setEvents(r.events || []);
      })
      .catch((e: any) => {
        if (!cancelled) setError(e?.message || 'Failed to load tool calls.');
      });
    return () => {
      cancelled = true;
    };
  }, [runId]);

  if (error) return <p className="text-xs text-red-600 dark:text-red-400">{error}</p>;
  if (events === null) {
    return (
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        <Loader2 className="h-3 w-3 animate-spin" /> Loading tool calls…
      </div>
    );
  }
  if (events.length === 0) {
    return <p className="text-xs text-muted-foreground">No events recorded for this run.</p>;
  }
  const tree = buildEventTree(events);
  return (
    <div className="space-y-1.5">
      {tree.map((node) => (
        <EventStep key={node.id} runId={runId} node={node} />
      ))}
    </div>
  );
}

function UnattributedRow({
  run,
  heartbeatTimeout,
}: {
  run: UnattributedRun;
  heartbeatTimeout?: number;
}) {
  // isIdle only reads last_seen_seconds; an UnattributedRun carries it, so the cast is safe.
  const idle = isIdle(run as unknown as FleetRun, heartbeatTimeout);
  return (
    <Card className={idle ? 'border-amber-300 dark:border-amber-800' : undefined}>
      <CardContent className="flex flex-col gap-3 py-3 lg:flex-row lg:items-center lg:gap-4">
        <div className="min-w-0 lg:w-48 lg:shrink-0">
          <div className="flex items-center gap-2">
            <Bot className="h-4 w-4 shrink-0 text-muted-foreground" />
            <span className="truncate font-semibold">{run.agent_name || 'Unknown agent'}</span>
          </div>
          {run.model && (
            <Badge variant="secondary" className="mt-1 text-[10px] font-mono">
              <Cpu className="mr-1 h-3 w-3" />
              {run.model}
            </Badge>
          )}
        </div>
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex items-center gap-1.5 text-sm text-muted-foreground">
            <Unlink className="h-3.5 w-3.5 shrink-0" />
            Not attributed to a repository yet
          </div>
          {run.session_id && (
            <MetaCell icon={FileText}>
              <span className="font-mono">{run.session_id}</span>
            </MetaCell>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 lg:w-44 lg:shrink-0 lg:flex-col lg:items-start lg:gap-1">
          <MetaCell icon={Clock}>run {formatAge(run.run_age_seconds)}</MetaCell>
          {run.last_seen_seconds != null && (
            <MetaCell icon={Activity}>
              <span className={idle ? 'text-amber-600 dark:text-amber-400' : ''}>
                seen {formatAge(run.last_seen_seconds)} ago{idle ? ' · idle' : ''}
              </span>
            </MetaCell>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

export default function FleetPage() {
  const queryClient = useQueryClient();

  const { data, isLoading, isError, error, refetch, isFetching } =
    useQuery<FleetResponse>({
      queryKey: FLEET_QUERY_KEY,
      queryFn: () => apiFetch<FleetResponse>('/fleet'),
    });

  // Liveness: refetch the snapshot on any fleet SSE frame, falling back to a 5s
  // poll if the stream errors (handled inside the hook).
  const invalidateFleet = () =>
    queryClient.invalidateQueries({ queryKey: FLEET_QUERY_KEY });
  const { connected } = useFleetStream(invalidateFleet);

  // Force-release dialog state.
  const [releaseTarget, setReleaseTarget] = useState<FleetRun | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);

  const openRelease = (run: FleetRun) => {
    setReleaseTarget(run);
    setDialogOpen(true);
  };

  const runs = data?.runs ?? [];
  const unattributed = data?.unattributed ?? [];
  const summary = data?.summary;

  return (
    <div className="container space-y-6 py-8">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold">
            <Activity className="h-6 w-6" />
            Fleet
            {connected && <LiveIndicator />}
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Every agent running right now — what it claimed, and whether its lock
            has gone stale.
          </p>
        </div>
        <div className="flex items-center gap-1">
          <Link
            href="/fleet/analytics"
            className="inline-flex h-8 items-center rounded-md border px-3 text-sm hover:bg-muted"
          >
            Analytics
          </Link>
          <Link
            href="/fleet/tools"
            className="inline-flex h-8 items-center rounded-md border px-3 text-sm hover:bg-muted"
          >
            Tools
          </Link>
          <Link
            href="/fleet/activity"
            className="inline-flex h-8 items-center rounded-md border px-3 text-sm hover:bg-muted"
          >
            Activity
          </Link>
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

      {/* Summary strip */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-6">
        <SummaryStat
          icon={Bot}
          label="Active"
          value={summary?.active_runs ?? 0}
        />
        <SummaryStat
          icon={Clock}
          label="Waiting"
          value={summary?.waiting ?? 0}
          tone={summary && (summary.waiting ?? 0) > 0 ? 'warn' : 'default'}
        />
        <SummaryStat
          icon={Workflow}
          label="In progress"
          value={summary?.in_progress ?? 0}
        />
        <SummaryStat
          icon={AlertTriangle}
          label="Blocked"
          value={summary?.blocked ?? 0}
          tone="warn"
        />
        <SummaryStat
          icon={ShieldAlert}
          label="Stuck"
          value={summary?.stuck ?? 0}
          tone={summary && summary.stuck > 0 ? 'danger' : 'default'}
        />
        <SummaryStat
          icon={Unlink}
          label="No task"
          value={summary?.unlinked_runs ?? 0}
          tone={summary && (summary.unlinked_runs ?? 0) > 0 ? 'warn' : 'default'}
        />
      </div>

      {/* Error */}
      {isError && (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {(error as Error)?.message || 'Failed to load the fleet snapshot.'}
        </div>
      )}

      {/* Loading */}
      {isLoading && (
        <div className="flex items-center justify-center py-16 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" />
          Loading fleet…
        </div>
      )}

      {/* Empty */}
      {!isLoading && !isError && runs.length === 0 && unattributed.length === 0 && (
        <div className="flex flex-col items-center justify-center py-16 text-center">
          <Bot className="mb-4 h-12 w-12 text-muted-foreground/40" />
          <h3 className="text-lg font-medium text-muted-foreground">
            No active agents
          </h3>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground/60">
            Running agents will appear here in real time as they claim work.
          </p>
        </div>
      )}

      {/* Agent rows — grouped by repository (its session runs nested under it) */}
      {!isLoading && !isError && runs.length > 0 && (
        <div className="space-y-4">
          {groupRunsByRepo(runs).map(({ repo, runs: repoRuns }) => (
            <div key={repo} className="space-y-2">
              <h2 className="flex items-center gap-2 px-1 text-sm font-semibold text-muted-foreground">
                <Workflow className="h-4 w-4" />
                {repo}
                <span className="font-normal text-muted-foreground/60">
                  ({repoRuns.length})
                </span>
              </h2>
              {repoRuns.map((run) => (
                <AgentRow
                  key={run.run_id}
                  run={run}
                  onForceRelease={openRelease}
                  heartbeatTimeout={data?.heartbeat_timeout_seconds}
                />
              ))}
            </div>
          ))}
        </div>
      )}

      {/* Unattributed — the caller's own running agents we couldn't place in a repo */}
      {!isLoading && !isError && unattributed.length > 0 && (
        <div className="space-y-2">
          <h2 className="flex items-center gap-2 pt-2 text-sm font-semibold text-muted-foreground">
            <Unlink className="h-4 w-4" />
            Unattributed ({unattributed.length})
            <span className="font-normal text-muted-foreground/60">
              — running, but not yet tied to a repository
            </span>
          </h2>
          {unattributed.map((run) => (
            <UnattributedRow
              key={run.run_id}
              run={run}
              heartbeatTimeout={data?.heartbeat_timeout_seconds}
            />
          ))}
        </div>
      )}

      <ForceReleaseDialog
        run={releaseTarget}
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        onReleased={invalidateFleet}
      />
    </div>
  );
}
