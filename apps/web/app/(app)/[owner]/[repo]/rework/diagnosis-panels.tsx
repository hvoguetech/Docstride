'use client';

import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import {
  Loader2,
  AlertTriangle,
  Bot,
  GitCompare,
  Repeat,
  ArrowRightLeft,
  ShieldCheck,
  AlertOctagon,
} from 'lucide-react';
import type { AttemptDiffResponse, SpecChurnResponse } from './types';
import { shortRunId, formatSpecValue } from './rework-helpers';

interface PanelProps {
  owner: string;
  repo: string;
  issueNumber: string;
  runA: string;
  runB: string;
}

/**
 * "Stuck agent?" — the PURE POSTGRES half. Diffs the two attempts' tool-call
 * timelines: repeated_actions (the agent doing the same thing again, with
 * repeated failures flagged in red) and divergent actions (only one attempt
 * did them).
 */
export function AttemptDiffPanel({
  owner,
  repo,
  issueNumber,
  runA,
  runB,
}: PanelProps) {
  const { data, isLoading, isError, error } = useQuery<AttemptDiffResponse>({
    queryKey: ['rework-attempt-diff', owner, repo, issueNumber, runA, runB],
    queryFn: () =>
      apiFetch<AttemptDiffResponse>(
        `/repos/${owner}/${repo}/rework/${issueNumber}/attempt-diff?run_a=${encodeURIComponent(
          runA
        )}&run_b=${encodeURIComponent(runB)}`
      ),
  });

  return (
    <Card className="border-sky-200 dark:border-sky-900">
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-sm font-semibold">
          <Bot className="h-4 w-4 text-sky-600 dark:text-sky-400" />
          Stuck agent?
          <span className="text-xs font-normal text-muted-foreground">
            what it did each time — Postgres
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <div className="flex items-center justify-center py-8 text-muted-foreground">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            Diffing attempts…
          </div>
        ) : isError ? (
          <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            {(error as Error)?.message || 'Failed to compute attempt diff'}
          </div>
        ) : data ? (
          <div className="space-y-4">
            {/* Summary */}
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Badge variant="secondary">{data.summary.repeated} repeated</Badge>
              <Badge
                variant={
                  data.summary.repeated_failures > 0 ? 'destructive' : 'secondary'
                }
              >
                {data.summary.repeated_failures} repeated failure
                {data.summary.repeated_failures === 1 ? '' : 's'}
              </Badge>
              <Badge variant="secondary">{data.summary.divergent} divergent</Badge>
              <span className="text-muted-foreground">
                {data.summary.run_a_events} vs {data.summary.run_b_events} events
              </span>
            </div>

            {data.summary.repeated_failures > 0 && (
              <div className="flex items-start gap-2 rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-800 dark:border-red-800 dark:bg-red-950 dark:text-red-200">
                <AlertOctagon className="mt-0.5 h-4 w-4 shrink-0" />
                <span>
                  The same action failed in <strong>both</strong> attempts — a
                  strong signal the agent is stuck in a loop, not a moving spec.
                </span>
              </div>
            )}

            {/* Repeated actions */}
            <div className="space-y-2">
              <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                <Repeat className="h-3.5 w-3.5" />
                Repeated actions (in both attempts)
              </h4>
              {data.repeated_actions.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  No actions were repeated across both attempts.
                </p>
              ) : (
                <ul className="space-y-1.5">
                  {data.repeated_actions.map((a) => (
                    <li
                      key={a.signature}
                      className={
                        'rounded-md border px-3 py-2 ' +
                        (a.repeated_failure
                          ? 'border-red-300 bg-red-50 dark:border-red-800 dark:bg-red-950'
                          : 'border-border bg-muted/30')
                      }
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        {a.tool_name && (
                          <Badge
                            variant={a.repeated_failure ? 'destructive' : 'outline'}
                            className="text-[10px]"
                          >
                            {a.tool_name}
                          </Badge>
                        )}
                        {a.repeated_failure && (
                          <span className="inline-flex items-center gap-1 text-[11px] font-medium text-red-700 dark:text-red-300">
                            <AlertOctagon className="h-3 w-3" />
                            repeated failure
                          </span>
                        )}
                        <span className="text-[11px] text-muted-foreground">
                          ×{a.run_a_count} / ×{a.run_b_count}
                        </span>
                      </div>
                      <code
                        className={
                          'mt-1 block break-words font-mono text-[11px] ' +
                          (a.repeated_failure
                            ? 'text-red-800 dark:text-red-200'
                            : 'text-foreground')
                        }
                      >
                        {a.signature}
                      </code>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* Divergent actions */}
            <div className="space-y-2">
              <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                <ArrowRightLeft className="h-3.5 w-3.5" />
                Divergent actions (only one attempt)
              </h4>
              {data.divergent.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  The two attempts took the same set of actions.
                </p>
              ) : (
                <ul className="space-y-1.5">
                  {data.divergent.map((a) => (
                    <li
                      key={`${a.present_in}:${a.signature}`}
                      className="rounded-md border border-border bg-muted/30 px-3 py-2"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge variant="outline" className="text-[10px]">
                          {a.present_in === 'run_a' ? 'Attempt A only' : 'Attempt B only'}
                        </Badge>
                        {a.tool_name && (
                          <Badge variant="secondary" className="text-[10px]">
                            {a.tool_name}
                          </Badge>
                        )}
                        <span className="text-[11px] text-muted-foreground">
                          ×{a.count}
                        </span>
                      </div>
                      <code className="mt-1 block break-words font-mono text-[11px]">
                        {a.signature}
                      </code>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

/**
 * "Moving spec?" — THE DOLT-BOUNDARY half. Renders dolt_diff of the issue/spec
 * row between the two attempts' snapshots, or a graceful unavailable/unchanged
 * state when the backend reports available:false (no snapshot, no bead, Dolt
 * down) or no fields changed.
 */
export function SpecChurnPanel({
  owner,
  repo,
  issueNumber,
  runA,
  runB,
}: PanelProps) {
  const { data, isLoading, isError, error } = useQuery<SpecChurnResponse>({
    queryKey: ['rework-spec-churn', owner, repo, issueNumber, runA, runB],
    queryFn: () =>
      apiFetch<SpecChurnResponse>(
        `/repos/${owner}/${repo}/rework/${issueNumber}/spec-churn?from_run=${encodeURIComponent(
          runA
        )}&to_run=${encodeURIComponent(runB)}`
      ),
  });

  return (
    <Card className="border-violet-200 dark:border-violet-900">
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-sm font-semibold">
          <GitCompare className="h-4 w-4 text-violet-600 dark:text-violet-400" />
          Moving spec?
          <span className="text-xs font-normal text-muted-foreground">
            what changed between attempts — Dolt
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <div className="flex items-center justify-center py-8 text-muted-foreground">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            Diffing snapshots…
          </div>
        ) : isError ? (
          <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            {(error as Error)?.message || 'Failed to compute spec churn'}
          </div>
        ) : data && data.available === false ? (
          <div className="flex flex-col items-center justify-center gap-2 py-8 text-center">
            <ShieldCheck className="h-8 w-8 text-muted-foreground/40" />
            <p className="text-sm font-medium text-muted-foreground">
              Spec churn unavailable
            </p>
            <p className="max-w-sm text-xs text-muted-foreground/70">{data.reason}</p>
          </div>
        ) : data && data.available === true && data.changes.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-2 py-8 text-center">
            <ShieldCheck className="h-8 w-8 text-emerald-500/60" />
            <p className="text-sm font-medium text-muted-foreground">
              Spec unchanged between attempts
            </p>
            <p className="max-w-sm text-xs text-muted-foreground/70">
              Dolt confirmed the issue row did not change between these two
              snapshots — the ground did not move. If the agent kept thrashing,
              look at the Postgres side.
            </p>
            <p className="font-mono text-[10px] text-muted-foreground/60">
              {shortRunId(data.from_snapshot)} → {shortRunId(data.to_snapshot)}
            </p>
          </div>
        ) : data && data.available === true ? (
          <div className="space-y-3">
            <p className="font-mono text-[10px] text-muted-foreground/70">
              dolt_diff {shortRunId(data.from_snapshot)} → {shortRunId(data.to_snapshot)}
            </p>
            <ul className="space-y-3">
              {data.changes.map((c) => (
                <li key={c.field} className="rounded-md border border-border">
                  <div className="border-b bg-muted/40 px-3 py-1.5">
                    <Badge variant="outline" className="text-[10px] capitalize">
                      {c.field}
                    </Badge>
                  </div>
                  <div className="grid grid-cols-1 gap-px bg-border sm:grid-cols-2">
                    <div className="bg-red-50 px-3 py-2 dark:bg-red-950/40">
                      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-red-700 dark:text-red-300">
                        before (attempt A)
                      </div>
                      <pre className="whitespace-pre-wrap break-words font-mono text-[11px] text-red-800 dark:text-red-200">
                        {formatSpecValue(c.from)}
                      </pre>
                    </div>
                    <div className="bg-emerald-50 px-3 py-2 dark:bg-emerald-950/40">
                      <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-emerald-700 dark:text-emerald-300">
                        after (attempt B)
                      </div>
                      <pre className="whitespace-pre-wrap break-words font-mono text-[11px] text-emerald-800 dark:text-emerald-200">
                        {formatSpecValue(c.to)}
                      </pre>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
