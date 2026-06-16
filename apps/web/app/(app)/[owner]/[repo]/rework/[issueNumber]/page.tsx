'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  ArrowLeft,
  Repeat,
  Loader2,
  AlertTriangle,
  Bot,
  Layers,
  Ban,
  RotateCcw,
  AlertCircle,
  GitCompare,
  Info,
} from 'lucide-react';
import type { ReworkDetailResponse, ReworkAttempt } from '../types';
import {
  OutcomeBadge,
  formatDateTime,
  shortRunId,
} from '../rework-helpers';
import { AttemptDiffPanel, SpecChurnPanel } from '../diagnosis-panels';

export default function ReworkDetailPage() {
  const params = useParams<{
    owner: string;
    repo: string;
    issueNumber: string;
  }>();
  const { owner, repo, issueNumber } = params;

  // The two selected attempts (run ids) to compare. Selecting a third clears the
  // older selection so exactly two are ever picked.
  const [selected, setSelected] = useState<string[]>([]);

  const { data, isLoading, isError, error } = useQuery<ReworkDetailResponse>({
    queryKey: ['rework-detail', owner, repo, issueNumber],
    queryFn: () =>
      apiFetch<ReworkDetailResponse>(
        `/repos/${owner}/${repo}/rework/${issueNumber}`
      ),
  });

  const attempts = data?.attempts ?? [];

  function toggle(runId: string) {
    setSelected((prev) => {
      if (prev.includes(runId)) return prev.filter((id) => id !== runId);
      if (prev.length < 2) return [...prev, runId];
      // Drop the oldest selection, keep the newest + this one.
      return [prev[1], runId];
    });
  }

  // Order the picked pair by attempt order so "A" is the earlier attempt and "B"
  // the later — which is what the diff/churn panels label.
  const bothPicked = selected.length === 2;
  const orderedPair = bothPicked
    ? [...selected].sort(
        (x, y) =>
          attempts.findIndex((a) => a.run_id === x) -
          attempts.findIndex((a) => a.run_id === y)
      )
    : null;
  const runA = orderedPair?.[0];
  const runB = orderedPair?.[1];
  const attemptIndex = (runId: string) =>
    attempts.findIndex((a) => a.run_id === runId);

  return (
    <div className="space-y-6">
      {/* Back link */}
      <Link
        href={`/${owner}/${repo}/rework`}
        className="inline-flex items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to rework hotspots
      </Link>

      {/* Header / rollup */}
      {isLoading ? (
        <div className="flex items-center justify-center py-12 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" />
          Loading rework detail…
        </div>
      ) : isError ? (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {(error as Error)?.message || 'Failed to load rework detail'}
        </div>
      ) : data ? (
        <>
          <Card>
            <CardHeader className="pb-3">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="outline" className="font-mono text-[11px]">
                  #{data.issue_number}
                </Badge>
                <CardTitle className="flex items-center gap-2 text-lg">
                  <Repeat className="h-5 w-5" />
                  {data.title || 'Untitled issue'}
                </CardTitle>
              </div>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-3 gap-4">
                <Rollup
                  icon={Layers}
                  label="Attempts"
                  value={data.attempt_count}
                  emphasize={data.attempt_count >= 3}
                />
                <Rollup
                  icon={Ban}
                  label="Blocker bounces"
                  value={data.blocker_count}
                  emphasize={data.blocker_count > 0}
                />
                <Rollup
                  icon={RotateCcw}
                  label="Reopens"
                  value={data.reopen_count}
                  emphasize={data.reopen_count > 0}
                />
              </div>
            </CardContent>
          </Card>

          {/* Attempts timeline + picker */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm font-semibold">
                <Layers className="h-4 w-4" />
                Attempts
                <span className="text-xs font-normal text-muted-foreground">
                  pick two to compare
                </span>
              </CardTitle>
            </CardHeader>
            <CardContent>
              {attempts.length === 0 ? (
                <p className="py-6 text-center text-sm text-muted-foreground">
                  No runs are bound to this issue.
                </p>
              ) : (
                <ol className="space-y-2">
                  {attempts.map((attempt, idx) => {
                    const isSelected = selected.includes(attempt.run_id);
                    const role =
                      bothPicked && runA === attempt.run_id
                        ? 'A'
                        : bothPicked && runB === attempt.run_id
                          ? 'B'
                          : null;
                    return (
                      <li key={attempt.run_id}>
                        <AttemptRow
                          owner={owner}
                          repo={repo}
                          index={idx + 1}
                          attempt={attempt}
                          isSelected={isSelected}
                          role={role}
                          onToggle={() => toggle(attempt.run_id)}
                        />
                      </li>
                    );
                  })}
                </ol>
              )}
            </CardContent>
          </Card>

          {/* Diagnosis: the two root causes, side by side */}
          {bothPicked && runA && runB ? (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <GitCompare className="h-4 w-4 text-muted-foreground" />
                <span className="font-medium">Comparing</span>
                <Badge variant="outline" className="text-[11px]">
                  A · attempt {attemptIndex(runA) + 1} · {shortRunId(runA)}
                </Badge>
                <span className="text-muted-foreground">vs</span>
                <Badge variant="outline" className="text-[11px]">
                  B · attempt {attemptIndex(runB) + 1} · {shortRunId(runB)}
                </Badge>
              </div>
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                <AttemptDiffPanel
                  owner={owner}
                  repo={repo}
                  issueNumber={issueNumber}
                  runA={runA}
                  runB={runB}
                />
                <SpecChurnPanel
                  owner={owner}
                  repo={repo}
                  issueNumber={issueNumber}
                  runA={runA}
                  runB={runB}
                />
              </div>
            </div>
          ) : (
            <div className="flex items-center gap-2 rounded-lg border border-dashed bg-muted/30 px-4 py-3 text-sm text-muted-foreground">
              <Info className="h-4 w-4 shrink-0" />
              Select {2 - selected.length} more attempt
              {2 - selected.length === 1 ? '' : 's'} above to compare a stuck
              agent (Postgres) against a moving spec (Dolt).
            </div>
          )}

          {/* report_blocker bounce trail */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm font-semibold">
                <Ban className="h-4 w-4" />
                Blocker bounce trail
                {data.blocker_trail.length > 0 && (
                  <span className="text-xs font-normal text-muted-foreground">
                    ({data.blocker_trail.length})
                  </span>
                )}
              </CardTitle>
            </CardHeader>
            <CardContent>
              {data.blocker_trail.length === 0 ? (
                <p className="py-4 text-center text-sm text-muted-foreground">
                  No <code className="font-mono text-xs">report_blocker</code>{' '}
                  bounces recorded for this spec.
                </p>
              ) : (
                <ul className="space-y-2">
                  {data.blocker_trail.map((b, idx) => (
                    <li
                      key={idx}
                      className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 dark:border-amber-900 dark:bg-amber-950/40"
                    >
                      <div className="flex items-start gap-2">
                        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                        <div className="min-w-0 flex-1">
                          <p className="whitespace-pre-wrap break-words text-sm text-amber-900 dark:text-amber-100">
                            {b.reason || 'Changes requested (no reason given)'}
                          </p>
                          <p className="mt-1 text-[11px] text-amber-700/80 dark:text-amber-300/70">
                            {formatDateTime(b.created_at)}
                          </p>
                        </div>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  );
}

function Rollup({
  icon: Icon,
  label,
  value,
  emphasize,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: number;
  emphasize?: boolean;
}) {
  return (
    <div className="rounded-lg border bg-muted/20 px-4 py-3">
      <div className="flex items-center gap-1.5 text-[11px] uppercase tracking-wide text-muted-foreground">
        <Icon className="h-3 w-3" />
        {label}
      </div>
      <div
        className={
          'mt-1 text-2xl font-bold ' +
          (emphasize ? 'text-amber-600 dark:text-amber-400' : '')
        }
      >
        {value}
      </div>
    </div>
  );
}

function AttemptRow({
  owner,
  repo,
  index,
  attempt,
  isSelected,
  role,
  onToggle,
}: {
  owner: string;
  repo: string;
  index: number;
  attempt: ReworkAttempt;
  isSelected: boolean;
  role: 'A' | 'B' | null;
  onToggle: () => void;
}) {
  return (
    <div
      className={
        'flex flex-wrap items-center gap-3 rounded-lg border px-3 py-2.5 transition-colors ' +
        (isSelected
          ? 'border-primary bg-primary/5'
          : 'border-border hover:bg-accent/40')
      }
    >
      <button
        type="button"
        onClick={onToggle}
        aria-pressed={isSelected}
        className={
          'flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs font-bold ' +
          (isSelected
            ? 'border-primary bg-primary text-primary-foreground'
            : 'border-muted-foreground/30 text-muted-foreground hover:border-primary')
        }
        aria-label={
          isSelected ? `Deselect attempt ${index}` : `Select attempt ${index}`
        }
      >
        {role ?? index}
      </button>

      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 font-medium">
            <Bot className="h-3.5 w-3.5 text-muted-foreground" />
            {attempt.agent_name || 'Unknown agent'}
          </span>
          <OutcomeBadge value={attempt.outcome || attempt.status} />
        </div>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-4 gap-y-0.5 text-[11px] text-muted-foreground">
          <span>{formatDateTime(attempt.started_at)}</span>
          <span className="inline-flex items-center gap-1">
            <Layers className="h-3 w-3" />
            {attempt.event_count} events
          </span>
          <span
            className={
              'inline-flex items-center gap-1 ' +
              (attempt.error_count > 0
                ? 'text-red-600 dark:text-red-400'
                : '')
            }
          >
            <AlertCircle className="h-3 w-3" />
            {attempt.error_count} error{attempt.error_count === 1 ? '' : 's'}
          </span>
        </div>
      </div>

      <Link href={`/${owner}/${repo}/runs/${attempt.run_id}`}>
        <Button variant="ghost" size="sm" className="text-xs">
          View run
        </Button>
      </Link>
    </div>
  );
}
