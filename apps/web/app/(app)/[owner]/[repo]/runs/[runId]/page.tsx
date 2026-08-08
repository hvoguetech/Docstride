'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Virtuoso } from 'react-virtuoso';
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
import { RunDecisionsPanel } from '@/components/runs/decisions-panel';
import type { EventNode, Run, RunEvent, RunEventsResponse } from '../types';
import { buildEventTree } from '../types';
import { EventStep } from '../event-step';
import { subscribeRunStream } from '@/lib/run-stream';
import { Reasoning } from '@/components/ai/reasoning';
import { Response } from '@/components/ai/response';
import { ReplayPlayer, type ReplayState } from '../replay-player';
import {
  RunStatusBadge,
  formatDateTime,
  formatDuration,
  issueNumbers,
} from '../run-helpers';

// Live SSE control-frame types: a connection ack, and the two that mean "the canonical
// timeline changed — refetch /events". Everything else is a timeline-row event dict
// (tagged source:'live') or a token delta (thinking_delta / text_delta).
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

  // The in-progress turn's token deltas (thinking / answer) for a streaming engine
  // (spec_planner / spec_writer). Accumulated in a ref and flushed once per frame so a
  // fast stream doesn't re-render per token; cleared when the persisted rows land on
  // run_completed. (Coding-agent runs emit no deltas → this stays empty and hidden.)
  const [liveDelta, setLiveDelta] = useState({ thinking: '', answer: '' });
  const deltaBufRef = useRef({ thinking: '', answer: '' });
  const rafRef = useRef<number | null>(null);
  const flushDelta = () => {
    if (rafRef.current != null) return;
    rafRef.current = requestAnimationFrame(() => {
      rafRef.current = null;
      setLiveDelta({ ...deltaBufRef.current });
    });
  };

  useEffect(() => {
    // Only stream while the run is live. Completed/failed runs are static and
    // read from the canonical /events query.
    if (!isRunning) {
      setStreaming(false);
      return;
    }

    const ac = new AbortController();
    deltaBufRef.current = { thinking: '', answer: '' };
    setLiveDelta({ thinking: '', answer: '' });

    const onFrame = (frame: import('@/lib/run-stream').RunFrame) => {
      const t = frame.type;
      // Control frames: the run finished or the transcript backfill rewrote the
      // canonical timeline. Refetch /events (the authoritative, deduped set),
      // drop optimistic live rows + deltas, and stop.
      if (t && LIVE_CONTROL_TYPES.has(t)) {
        if (t === 'connected') {
          setStreaming(true);
          return;
        }
        void refetchEventsRef.current();
        setLiveEvents(new Map());
        deltaBufRef.current = { thinking: '', answer: '' };
        setLiveDelta({ thinking: '', answer: '' });
        setStreaming(false);
        ac.abort();
        return;
      }
      // Token deltas from a streaming engine → the live in-progress-turn panel.
      if (t === 'thinking_delta') { deltaBufRef.current.thinking += frame.text ?? ''; flushDelta(); return; }
      if (t === 'text_delta') { deltaBufRef.current.answer += frame.text ?? ''; flushDelta(); return; }
      // Otherwise it's a persisted timeline row. De-dupe by id.
      const id = frame.id;
      if (id == null) return;
      const row: RunEvent = { ...frame, id, seq: frame.seq ?? 0 };
      setLiveEvents((prev) => {
        const next = new Map(prev);
        next.set(id, row);
        return next;
      });
    };

    // Lossless reconnect: `fetch`-based SSE has no auto-reconnect, so on a transient
    // drop we consolidate (refetch /events to backfill any missed rows) and re-subscribe
    // until the run completes (which aborts the loop) or the effect tears down.
    setStreaming(true);
    (async () => {
      while (!ac.signal.aborted) {
        try {
          await subscribeRunStream(runId, { signal: ac.signal, onFrame });
        } catch (e) {
          if ((e as { name?: string })?.name === 'AbortError' || ac.signal.aborted) break;
        }
        if (ac.signal.aborted) break;
        setStreaming(false);
        await new Promise((r) => setTimeout(r, 1500));
        if (ac.signal.aborted) break;
        try { await refetchEventsRef.current(); } catch { /* keep retrying */ }
        setStreaming(true);
      }
    })();

    return () => {
      ac.abort();
      if (rafRef.current != null) { cancelAnimationFrame(rafRef.current); rafRef.current = null; }
      setStreaming(false);
    };
  }, [isRunning, runId]);

  // Once the run is no longer running, any leftover optimistic rows are
  // superseded by the canonical /events query — clear them.
  useEffect(() => {
    if (!isRunning && liveEvents.size > 0) {
      setLiveEvents(new Map());
    }
    if (!isRunning && (liveDelta.thinking || liveDelta.answer)) {
      setLiveDelta({ thinking: '', answer: '' });
    }
  }, [isRunning, liveEvents.size, liveDelta.thinking, liveDelta.answer]);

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

      {/* Decisions made in this run — options surfaced + the choice made (hidden when none). */}
      <RunDecisionsPanel runId={runId} />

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
            <>
              {/* Virtualized so a long run (thousands of steps) stays smooth; useWindowScroll
                  keeps the natural page scroll (the app shell is window-scrolled, not an inner
                  overflow container). followOutput live-tails while the run is streaming. */}
              <Virtuoso
                useWindowScroll
                data={tree}
                computeItemKey={(_, node) => node.id}
                followOutput={isRunning ? 'smooth' : false}
                itemContent={(_, node) => {
                  const [min, max] = replayOn ? subtreeSeqRange(node) : [0, 0];
                  // Highlight the step whose subtree straddles the cursor; dim steps
                  // whose entire subtree is still ahead of the cursor.
                  const highlighted = replayOn && min <= cursorSeq && cursorSeq <= max;
                  const dimmed = replayOn && min > cursorSeq;
                  return (
                    <div className="pb-1.5">
                      <EventStep runId={runId} node={node} highlighted={highlighted} dimmed={dimmed} />
                    </div>
                  );
                }}
              />
              {/* The in-progress turn for a streaming engine (spec_planner / spec_writer):
                  reasoning + answer as tokens arrive, superseded by the persisted rows on
                  run_completed. Empty (hidden) for coding-agent runs, which emit no deltas. */}
              {(liveDelta.thinking || liveDelta.answer) && (
                <div className="mt-2 space-y-2 rounded-md border border-dashed p-2">
                  <div className="text-[10px] uppercase tracking-wide text-muted-foreground">Live</div>
                  <Reasoning text={liveDelta.thinking} active={streaming} />
                  {liveDelta.answer && (
                    <Response className="text-[12px] leading-relaxed">{liveDelta.answer}</Response>
                  )}
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
