'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch, API_URL, getToken } from '@/lib/use-api';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Separator } from '@/components/ui/separator';
import {
  Activity,
  ArrowLeft,
  Loader2,
  AlertTriangle,
  Hash,
  Clock,
  Cpu,
  Coins,
  DollarSign,
  Layers,
  PlayCircle,
  GitCompare,
  Repeat,
} from 'lucide-react';
import { ChurnBadge } from '@/components/runs/churn-badge';
import type { EventNode, Run, RunEvent, RunEventsResponse } from '../types';
import { buildEventTree } from '../types';
import { EventStep } from '../event-step';
import { ReplayPlayer, type ReplayState } from '../replay-player';
import {
  RunStatusBadge,
  formatDateTime,
  formatDuration,
  issueNumbers,
} from '../run-helpers';

// A live SSE frame is either a control message (run_completed / reconciled /
// connected) or a timeline-row event dict tagged source:'live'. Control frames
// carry a `type` that isn't a real event type and no numeric `seq`.
type LiveFrame = (RunEvent & { source?: string }) & {
  type?: string | null;
};

const LIVE_CONTROL_TYPES = new Set(['connected', 'run_completed', 'reconciled']);

// Small pulsing "LIVE" badge shown while an SSE stream is attached to a running run.
function LiveIndicator() {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-red-300 bg-red-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-red-600 dark:border-red-800 dark:bg-red-950 dark:text-red-400">
      <span className="relative flex h-2 w-2">
        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-red-500 opacity-75" />
        <span className="relative inline-flex h-2 w-2 rounded-full bg-red-500" />
      </span>
      Live
    </span>
  );
}

function MetaItem({
  icon: Icon,
  label,
  value,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: React.ReactNode;
}) {
  return (
    <div className="space-y-0.5">
      <div className="flex items-center gap-1.5 text-[11px] uppercase tracking-wide text-muted-foreground">
        <Icon className="h-3 w-3" />
        {label}
      </div>
      <div className="text-sm font-medium">{value}</div>
    </div>
  );
}

export default function RunDetailPage() {
  const params = useParams<{ owner: string; repo: string; runId: string }>();
  const { owner, repo, runId } = params;

  const runQuery = useQuery<Run>({
    queryKey: ['run', runId],
    queryFn: () => apiFetch<Run>(`/runs/${runId}`),
  });

  const eventsQuery = useQuery<RunEventsResponse>({
    queryKey: ['run-events', runId],
    queryFn: () => apiFetch<RunEventsResponse>(`/runs/${runId}/events`),
  });

  const run = runQuery.data;
  const isRunning = (run?.status || '').toLowerCase() === 'running';

  // Live events arriving over SSE while the run is still running. Keyed by event
  // id so re-delivery of the same frame can't create duplicate rows; the final
  // /events refetch on reconcile/complete replaces these with the canonical set.
  const [liveEvents, setLiveEvents] = useState<Map<string, RunEvent>>(new Map());
  const [streaming, setStreaming] = useState(false);
  // Keep the latest refetch in a ref so the EventSource effect doesn't re-open
  // every time TanStack Query hands us a new refetch identity.
  const refetchEventsRef = useRef(eventsQuery.refetch);
  refetchEventsRef.current = eventsQuery.refetch;

  useEffect(() => {
    // Only stream while the run is live. Completed/failed runs are static and
    // read from the canonical /events query.
    if (!isRunning) {
      setStreaming(false);
      return;
    }

    const token = getToken();
    // EventSource can't set an Authorization header — the backend stream
    // endpoint accepts the JWT as a ?token= query param for this reason.
    const url = new URL(`${API_URL}/api/v1/runs/${runId}/stream`);
    if (token) url.searchParams.set('token', token);

    let closed = false;
    const es = new EventSource(url.toString());

    es.onopen = () => {
      if (!closed) setStreaming(true);
    };

    es.onmessage = (msg) => {
      if (closed) return;
      let frame: LiveFrame;
      try {
        frame = JSON.parse(msg.data);
      } catch {
        return; // ignore malformed / keepalive frames
      }
      const frameType = frame.type;

      // Control frames: the run finished or the transcript backfill rewrote the
      // canonical timeline. Refetch /events (the authoritative, deduped set),
      // drop optimistic live rows, and stop streaming.
      if (frameType && LIVE_CONTROL_TYPES.has(frameType)) {
        if (frameType === 'connected') {
          setStreaming(true);
          return;
        }
        // reconciled | run_completed
        void refetchEventsRef.current();
        setLiveEvents(new Map());
        setStreaming(false);
        closed = true;
        es.close();
        return;
      }

      // Otherwise it's a live timeline row. De-dupe by id.
      if (frame.id == null) return;
      setLiveEvents((prev) => {
        const next = new Map(prev);
        next.set(frame.id, frame as RunEvent);
        return next;
      });
    };

    es.onerror = () => {
      // EventSource auto-reconnects on transient errors; only reflect the
      // not-currently-connected state in the indicator.
      if (!closed) setStreaming(false);
    };

    return () => {
      closed = true;
      es.close();
      setStreaming(false);
    };
  }, [isRunning, runId]);

  // Once the run is no longer running, any leftover optimistic rows are
  // superseded by the canonical /events query — clear them.
  useEffect(() => {
    if (!isRunning && liveEvents.size > 0) {
      setLiveEvents(new Map());
    }
  }, [isRunning, liveEvents.size]);

  const canonicalEvents = eventsQuery.data?.events ?? [];

  // Merge canonical (from /events) with optimistic live rows, de-duping by id so
  // a row already in the canonical set never double-renders. Sort by seq.
  const events = useMemo(() => {
    if (liveEvents.size === 0) return canonicalEvents;
    const byId = new Map<string, RunEvent>();
    for (const e of canonicalEvents) byId.set(e.id, e);
    for (const [id, e] of liveEvents) {
      if (!byId.has(id)) byId.set(id, e);
    }
    return Array.from(byId.values()).sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0));
  }, [canonicalEvents, liveEvents]);

  const [toolsOnly, setToolsOnly] = useState(false);
  // "Tools only" hides reasoning/message events so tool calls are scannable. Filtering
  // the flat list before buildEventTree can orphan a tool event whose parent was a
  // hidden message — fine, it just renders at the top level.
  const visibleEvents = toolsOnly
    ? events.filter((e) => e.type === 'tool_use' || e.type === 'tool_result' || e.is_error)
    : events;
  const tree = buildEventTree(visibleEvents);
  const issues = issueNumbers(run?.beads);

  // ── Replay (nhi.10): a client-side cursor over the ordered events. cursor === -1
  // means replay is off (the full timeline shows normally). When on, we highlight
  // the top-level step whose subtree contains the cursor event and dim steps that
  // come entirely after it. ──
  const [replay, setReplay] = useState<ReplayState>({ cursor: -1, playing: false });
  const replayOn = replay.cursor >= 0 && events.length > 0;

  // The seq of the event under the cursor — the boundary for reveal/dim.
  const cursorSeq = replayOn ? events[Math.min(replay.cursor, events.length - 1)]?.seq ?? 0 : 0;
  const cursorEventId = replayOn
    ? events[Math.min(replay.cursor, events.length - 1)]?.id
    : null;

  // Min/max seq within a node's subtree, to decide highlight (cursor inside) and
  // dim (whole subtree past the cursor).
  const subtreeSeqRange = (node: EventNode): [number, number] => {
    let min = node.seq ?? 0;
    let max = node.seq ?? 0;
    for (const child of node.children) {
      const [cmin, cmax] = subtreeSeqRange(child);
      if (cmin < min) min = cmin;
      if (cmax > max) max = cmax;
    }
    return [min, max];
  };

  const replayLabel = (() => {
    if (!cursorEventId) return null;
    const ev = events.find((e) => e.id === cursorEventId);
    if (!ev) return null;
    const kind = ev.tool_name || ev.type || ev.role || 'event';
    const preview = ev.preview ? ` — ${ev.preview}` : '';
    return `${kind}${preview}`.slice(0, 120);
  })();

  return (
    <div className="space-y-6">
      {/* Back link */}
      <Link
        href={`/${owner}/${repo}/runs`}
        className="inline-flex items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to runs
      </Link>

      {/* Run header */}
      {runQuery.isLoading ? (
        <div className="flex items-center justify-center py-12 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" />
          Loading run…
        </div>
      ) : runQuery.isError ? (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {(runQuery.error as Error)?.message || 'Failed to load run'}
        </div>
      ) : run ? (
        <Card>
          <CardHeader className="pb-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <CardTitle className="flex items-center gap-2 text-lg">
                <Activity className="h-5 w-5" />
                {run.agent_name || 'Unknown agent'}
              </CardTitle>
              <div className="flex items-center gap-2">
                {isRunning && streaming && <LiveIndicator />}
                {/* Advisory loop/churn signal (atlas #235) — renders only when flagged. */}
                <ChurnBadge runId={runId} />
                <RunStatusBadge status={run.status} />
              </div>
            </div>
            <p className="font-mono text-xs text-muted-foreground">{run.run_id}</p>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
              <MetaItem
                icon={Cpu}
                label="Model"
                value={run.model || '—'}
              />
              <MetaItem
                icon={Clock}
                label="Duration"
                value={formatDuration(run.started_at, run.ended_at)}
              />
              <MetaItem
                icon={Coins}
                label="Tokens"
                value={run.total_tokens != null ? run.total_tokens.toLocaleString() : '—'}
              />
              <MetaItem
                icon={DollarSign}
                label="Cost"
                value={run.total_cost != null ? `$${run.total_cost.toFixed(4)}` : '—'}
              />
              <MetaItem
                icon={Layers}
                label="Events"
                value={run.event_count ?? events.length}
              />
              <MetaItem
                icon={Repeat}
                label="Turns"
                value={run.turns != null ? run.turns.toLocaleString() : '—'}
              />
              <MetaItem
                icon={Activity}
                label="Outcome"
                value={run.outcome || '—'}
              />
            </div>

            <Separator />

            <div className="grid grid-cols-1 gap-4 text-xs text-muted-foreground sm:grid-cols-2">
              <div>
                <span className="font-medium text-foreground">Started:</span>{' '}
                {formatDateTime(run.started_at)}
              </div>
              <div>
                <span className="font-medium text-foreground">Ended:</span>{' '}
                {formatDateTime(run.ended_at)}
              </div>
              {run.session_id && (
                <div className="sm:col-span-2">
                  <span className="font-medium text-foreground">Session:</span>{' '}
                  <span className="font-mono">{run.session_id}</span>
                </div>
              )}
            </div>

            {issues.length > 0 && (
              <>
                <Separator />
                <div className="flex flex-wrap items-center gap-2">
                  <span className="flex items-center gap-1 text-xs font-medium text-muted-foreground">
                    <Hash className="h-3 w-3" />
                    Bound tasks:
                  </span>
                  {issues.map((n) => (
                    <Link key={n} href={`/${owner}/${repo}/issues/${n}`}>
                      <Badge variant="outline" className="cursor-pointer text-[11px]">
                        #{n}
                      </Badge>
                    </Link>
                  ))}
                </div>
              </>
            )}
          </CardContent>
        </Card>
      ) : null}

      {/* Timeline */}
      <Card>
        <CardHeader className="pb-3">
          <div className="flex items-center justify-between">
            <CardTitle className="flex items-center gap-2 text-sm font-semibold">
              <Layers className="h-4 w-4" />
              Event Timeline
              {events.length > 0 && (
                <span className="text-xs font-normal text-muted-foreground">
                  ({events.length})
                </span>
              )}
              {isRunning && streaming && <LiveIndicator />}
            </CardTitle>
            <div className="flex items-center gap-1">
              <Button
                variant={replayOn ? 'secondary' : 'ghost'}
                size="sm"
                className="gap-1.5"
                onClick={() =>
                  setReplay((s) =>
                    s.cursor >= 0
                      ? { cursor: -1, playing: false }
                      : { cursor: 0, playing: false }
                  )
                }
                disabled={events.length === 0}
              >
                <PlayCircle className="h-4 w-4" />
                Replay
              </Button>
              <Button variant="ghost" size="sm" className="gap-1.5" asChild>
                <Link href={`/${owner}/${repo}/runs/diff?run_a=${runId}`}>
                  <GitCompare className="h-4 w-4" />
                  Compare
                </Link>
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => eventsQuery.refetch()}
                disabled={eventsQuery.isFetching}
              >
                {eventsQuery.isFetching ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  '↻'
                )}
              </Button>
            </div>
          </div>
          {replayOn && (
            <div className="pt-2">
              <ReplayPlayer
                total={events.length}
                state={replay}
                setState={setReplay}
                currentLabel={replayLabel}
              />
            </div>
          )}
        </CardHeader>
        <CardContent>
          <div className="mb-3 flex items-center gap-2">
            <Button
              size="sm"
              variant={toolsOnly ? 'default' : 'outline'}
              onClick={() => setToolsOnly((v) => !v)}
            >
              {toolsOnly ? 'Showing tool calls' : 'Tools only'}
            </Button>
            {toolsOnly && (
              <span className="text-xs text-muted-foreground">Reasoning &amp; messages hidden</span>
            )}
          </div>
          {eventsQuery.isLoading ? (
            <div className="flex items-center justify-center py-10 text-muted-foreground">
              <Loader2 className="mr-2 h-5 w-5 animate-spin" />
              Loading events…
            </div>
          ) : eventsQuery.isError ? (
            <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              {(eventsQuery.error as Error)?.message || 'Failed to load events'}
            </div>
          ) : tree.length === 0 ? (
            <div className="py-10 text-center text-sm text-muted-foreground">
              No events recorded for this run.
            </div>
          ) : (
            <div className="space-y-1.5">
              {tree.map((node) => {
                const [min, max] = replayOn ? subtreeSeqRange(node) : [0, 0];
                // Highlight the step whose subtree straddles the cursor; dim steps
                // whose entire subtree is still ahead of the cursor.
                const highlighted =
                  replayOn && min <= cursorSeq && cursorSeq <= max;
                const dimmed = replayOn && min > cursorSeq;
                return (
                  <EventStep
                    key={node.id}
                    runId={runId}
                    node={node}
                    highlighted={highlighted}
                    dimmed={dimmed}
                  />
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
