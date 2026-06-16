'use client';

/**
 * Run DIFF view (nhi.10).
 *
 * Side-by-side step alignment of two runs. Reads run_a / run_b from the query
 * string (the Compare affordances on the list/detail pages deep-link here) or
 * lets you pick them. Calls GET /api/v1/runs/diff?run_a=&run_b= and renders each
 * aligned step tinted by status — same (muted), changed (amber, both shown),
 * only_a (red), only_b (green) — reusing the inspector's EventStep body for the
 * rich per-step view.
 */

import { useMemo, useState } from 'react';
import Link from 'next/link';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  GitCompare,
  ArrowLeft,
  Loader2,
  AlertTriangle,
  FileText,
  Equal,
} from 'lucide-react';
import type {
  DiffStatus,
  DiffStep,
  RunDiffResponse,
  RunEvent,
  RunsResponse,
} from '../types';
import { buildEventTree } from '../types';
import { EventStep } from '../event-step';
import { RunStatusBadge } from '../run-helpers';

const STATUS_META: Record<
  DiffStatus,
  { label: string; badge: string; row: string }
> = {
  same: {
    label: 'same',
    badge: 'border-muted-foreground/30 text-muted-foreground',
    row: 'opacity-60',
  },
  changed: {
    label: 'changed',
    badge:
      'border-amber-400 text-amber-700 dark:border-amber-600 dark:text-amber-300',
    row: 'border-amber-300 bg-amber-50/40 dark:border-amber-800 dark:bg-amber-950/20',
  },
  only_a: {
    label: 'only in A',
    badge: 'border-red-400 text-red-700 dark:border-red-600 dark:text-red-300',
    row: 'border-red-300 bg-red-50/40 dark:border-red-800 dark:bg-red-950/20',
  },
  only_b: {
    label: 'only in B',
    badge:
      'border-emerald-400 text-emerald-700 dark:border-emerald-600 dark:text-emerald-300',
    row: 'border-emerald-300 bg-emerald-50/40 dark:border-emerald-800 dark:bg-emerald-950/20',
  },
};

/** One side of a diff step: renders the inspector EventStep, or a placeholder. */
function DiffCell({
  runId,
  event,
  absent,
}: {
  runId: string;
  event: RunEvent | null;
  absent: string;
}) {
  if (!event) {
    return (
      <div className="flex min-h-[44px] items-center justify-center rounded-md border border-dashed text-[11px] italic text-muted-foreground">
        {absent}
      </div>
    );
  }
  // buildEventTree over a single-event list gives us the EventNode shape the
  // inspector's EventStep already knows how to render (no children at top level).
  const node = buildEventTree([event])[0];
  return <EventStep runId={runId} node={node} />;
}

function FilesTouched({ title, files }: { title: string; files: string[] }) {
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-1.5 text-[11px] uppercase tracking-wide text-muted-foreground">
        <FileText className="h-3 w-3" />
        {title} ({files.length})
      </div>
      {files.length === 0 ? (
        <p className="text-[11px] italic text-muted-foreground">No files touched</p>
      ) : (
        <ul className="space-y-0.5">
          {files.map((f) => (
            <li key={f} className="truncate font-mono text-[11px]">
              {f}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function SummaryStat({
  status,
  count,
}: {
  status: DiffStatus;
  count: number;
}) {
  const meta = STATUS_META[status];
  return (
    <Badge variant="outline" className={`gap-1.5 ${meta.badge}`}>
      {meta.label}
      <span className="font-mono tabular-nums">{count}</span>
    </Badge>
  );
}

function RunPicker({
  label,
  value,
  runs,
  onChange,
}: {
  label: string;
  value: string;
  runs: RunsResponse['runs'];
  onChange: (v: string) => void;
}) {
  return (
    <div className="space-y-1.5">
      <label className="text-xs font-medium">{label}</label>
      <Select value={value || undefined} onValueChange={onChange}>
        <SelectTrigger className="h-9 w-72">
          <SelectValue placeholder="Select a run…" />
        </SelectTrigger>
        <SelectContent>
          {runs.map((r) => (
            <SelectItem key={r.run_id} value={r.run_id}>
              <span className="truncate">
                {r.agent_name || 'Unknown'} ·{' '}
                <span className="font-mono text-[10px]">
                  {r.run_id.slice(0, 8)}
                </span>{' '}
                · {r.status}
              </span>
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

export default function RunDiffPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const { owner, repo } = params;
  const router = useRouter();
  const searchParams = useSearchParams();

  const runA = searchParams.get('run_a') ?? '';
  const runB = searchParams.get('run_b') ?? '';

  // Local picker state seeds from the query string; "Compare" pushes it to the URL
  // so the view is shareable / deep-linkable.
  const [pickA, setPickA] = useState(runA);
  const [pickB, setPickB] = useState(runB);

  // Runs list for the pickers.
  const runsQuery = useQuery<RunsResponse>({
    queryKey: ['runs', owner, repo, 'diff-picker'],
    queryFn: () => apiFetch<RunsResponse>(`/runs?limit=200`),
  });
  const runs = runsQuery.data?.runs ?? [];

  const bothSelected = !!runA && !!runB;

  const diffQuery = useQuery<RunDiffResponse>({
    queryKey: ['run-diff', runA, runB],
    queryFn: () =>
      apiFetch<RunDiffResponse>(
        `/runs/diff?run_a=${encodeURIComponent(runA)}&run_b=${encodeURIComponent(runB)}`
      ),
    enabled: bothSelected,
  });

  const summary = diffQuery.data?.summary;
  const steps = diffQuery.data?.steps ?? [];

  const applyCompare = () => {
    if (!pickA || !pickB) return;
    const qs = new URLSearchParams({ run_a: pickA, run_b: pickB });
    router.push(`/${owner}/${repo}/runs/diff?${qs.toString()}`);
  };

  const counts = useMemo(
    () =>
      summary
        ? ([
            ['same', summary.same],
            ['changed', summary.changed],
            ['only_a', summary.only_a],
            ['only_b', summary.only_b],
          ] as [DiffStatus, number][])
        : [],
    [summary]
  );

  return (
    <div className="space-y-6">
      <Link
        href={`/${owner}/${repo}/runs`}
        className="inline-flex items-center gap-1.5 text-sm text-muted-foreground transition-colors hover:text-foreground"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to runs
      </Link>

      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold">
          <GitCompare className="h-6 w-6" />
          Run Diff
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Align two runs of the same task step-by-step to see what changed.
        </p>
      </div>

      {/* Pickers */}
      <Card>
        <CardContent className="flex flex-wrap items-end gap-3 pt-6">
          <RunPicker label="Run A" value={pickA} runs={runs} onChange={setPickA} />
          <RunPicker label="Run B" value={pickB} runs={runs} onChange={setPickB} />
          <Button
            onClick={applyCompare}
            disabled={!pickA || !pickB || pickA === pickB}
            className="gap-1.5"
          >
            <GitCompare className="h-4 w-4" />
            Compare
          </Button>
          {pickA && pickB && pickA === pickB && (
            <p className="text-[11px] text-amber-600">Pick two different runs.</p>
          )}
        </CardContent>
      </Card>

      {!bothSelected && (
        <div className="flex flex-col items-center justify-center py-16 text-center">
          <GitCompare className="mb-4 h-12 w-12 text-muted-foreground/40" />
          <h3 className="text-lg font-medium text-muted-foreground">
            Select two runs to compare
          </h3>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground/60">
            Choose Run A and Run B above, or open this page with a{' '}
            <code className="font-mono">?run_a=&run_b=</code> link from a run.
          </p>
        </div>
      )}

      {bothSelected && diffQuery.isLoading && (
        <div className="flex items-center justify-center py-16 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" />
          Computing diff…
        </div>
      )}

      {bothSelected && diffQuery.isError && (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {(diffQuery.error as Error)?.message || 'Failed to compute diff'}
        </div>
      )}

      {/* Summary */}
      {summary && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm font-semibold">Summary</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              {counts.map(([status, count]) => (
                <SummaryStat key={status} status={status} count={count} />
              ))}
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-xs">
                  <span className="font-semibold">Run A outcome:</span>
                  <RunStatusBadge status={summary.outcome_a} />
                </div>
                <FilesTouched title="Files touched (A)" files={summary.files_touched_a} />
              </div>
              <div className="space-y-2">
                <div className="flex items-center gap-2 text-xs">
                  <span className="font-semibold">Run B outcome:</span>
                  <RunStatusBadge status={summary.outcome_b} />
                </div>
                <FilesTouched title="Files touched (B)" files={summary.files_touched_b} />
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Aligned steps */}
      {summary && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-sm font-semibold">
              <Equal className="h-4 w-4" />
              Aligned Steps
              <span className="text-xs font-normal text-muted-foreground">
                ({steps.length})
              </span>
            </CardTitle>
            <div className="mt-2 grid grid-cols-[1.25rem_1fr_1fr] items-center gap-3 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
              <span />
              <span>Run A</span>
              <span>Run B</span>
            </div>
          </CardHeader>
          <CardContent>
            {steps.length === 0 ? (
              <div className="py-10 text-center text-sm text-muted-foreground">
                No steps to align.
              </div>
            ) : (
              <div className="space-y-2">
                {steps.map((step, idx) => (
                  <DiffStepRow
                    key={idx}
                    step={step}
                    runA={runA}
                    runB={runB}
                  />
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function DiffStepRow({
  step,
  runA,
  runB,
}: {
  step: DiffStep;
  runA: string;
  runB: string;
}) {
  const meta = STATUS_META[step.status];
  return (
    <div
      className={`grid grid-cols-[1.25rem_1fr_1fr] gap-3 rounded-md border p-2 ${meta.row}`}
    >
      <div className="flex items-start justify-center pt-1">
        <Badge
          variant="outline"
          className={`whitespace-nowrap text-[9px] ${meta.badge}`}
        >
          {meta.label}
        </Badge>
      </div>
      <DiffCell runId={runA} event={step.a} absent="— absent in A —" />
      <DiffCell runId={runB} event={step.b} absent="— absent in B —" />
    </div>
  );
}
