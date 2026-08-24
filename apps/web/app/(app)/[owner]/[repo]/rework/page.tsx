'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from '@/components/ui/table';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Repeat,
  Loader2,
  AlertTriangle,
  ChevronRight,
  Users,
  Ban,
  RotateCcw,
} from 'lucide-react';
import type { ReworkHotspotsResponse } from './types';
import { OutcomeBadge } from './rework-helpers';

export default function ReworkHotspotsPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const { owner, repo } = params;

  const { data, isLoading, isError, error, refetch, isFetching } =
    useQuery<ReworkHotspotsResponse>({
      queryKey: ['rework-hotspots', owner, repo],
      queryFn: () =>
        apiFetch<ReworkHotspotsResponse>(`/repos/${owner}/${repo}/rework`),
    });

  const hotspots = data?.hotspots ?? [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold">
            <Repeat className="h-6 w-6" />
            Rework Hotspots
          </h1>
          <p className="mt-1 max-w-2xl text-sm text-muted-foreground">
            Issues worked by the same or several agents over and over. Open one
            to see why it&apos;s thrashing — a stuck agent (Postgres telemetry)
            or a moving spec (Dolt versioning).
          </p>
        </div>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => refetch()}
          disabled={isFetching}
        >
          {isFetching ? <Loader2 className="h-4 w-4 animate-spin" /> : '↻'}
        </Button>
      </div>

      {/* Loading */}
      {isLoading && (
        <div className="flex items-center justify-center py-16 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" />
          Loading rework hotspots…
        </div>
      )}

      {/* Error */}
      {isError && (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {(error as Error)?.message || 'Failed to load rework hotspots'}
        </div>
      )}

      {/* Empty */}
      {!isLoading && !isError && hotspots.length === 0 && (
        <div className="flex flex-col items-center justify-center py-16 text-center">
          <Repeat className="mb-4 h-12 w-12 text-muted-foreground/40" />
          <h3 className="text-lg font-medium text-muted-foreground">
            No rework detected
          </h3>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground/60">
            No issue in this repo has been worked by enough distinct runs to
            count as a rework hotspot.
          </p>
        </div>
      )}

      {/* Table */}
      {!isLoading && !isError && hotspots.length > 0 && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Issue</TableHead>
              <TableHead>Attempts</TableHead>
              <TableHead>Agents</TableHead>
              <TableHead>Last outcome</TableHead>
              <TableHead>Blockers</TableHead>
              <TableHead>Reopens</TableHead>
              <TableHead aria-hidden />
            </TableRow>
          </TableHeader>
          <TableBody>
                  {hotspots.map((h) => (
                    <TableRow
                      key={h.issue_number}
                      className="group hover:bg-muted/60"
                    >
                      <TableCell>
                        <Link
                          href={`/${owner}/${repo}/rework/${h.issue_number}`}
                          className="block"
                        >
                          <div className="flex items-center gap-2">
                            <Badge
                              variant="outline"
                              className="font-mono text-[11px]"
                            >
                              #{h.issue_number}
                            </Badge>
                            <span className="font-medium group-hover:text-primary">
                              {h.title || 'Untitled issue'}
                            </span>
                          </div>
                        </Link>
                      </TableCell>
                      <TableCell>
                        <Badge
                          variant={h.attempt_count >= 3 ? 'destructive' : 'secondary'}
                          className="text-[11px]"
                        >
                          {h.attempt_count} attempts
                        </Badge>
                      </TableCell>
                      <TableCell>
                        <span className="inline-flex items-center gap-1 text-muted-foreground">
                          <Users className="h-3.5 w-3.5" />
                          {h.distinct_agents}
                        </span>
                      </TableCell>
                      <TableCell>
                        <OutcomeBadge value={h.last_outcome} />
                      </TableCell>
                      <TableCell>
                        <span
                          className={
                            'inline-flex items-center gap-1 ' +
                            (h.blocker_count > 0
                              ? 'text-amber-600 dark:text-amber-400'
                              : 'text-muted-foreground')
                          }
                        >
                          <Ban className="h-3.5 w-3.5" />
                          {h.blocker_count}
                        </span>
                      </TableCell>
                      <TableCell>
                        <span
                          className={
                            'inline-flex items-center gap-1 ' +
                            (h.reopen_count > 0
                              ? 'text-amber-600 dark:text-amber-400'
                              : 'text-muted-foreground')
                          }
                        >
                          <RotateCcw className="h-3.5 w-3.5" />
                          {h.reopen_count}
                        </span>
                      </TableCell>
                      <TableCell className="text-right">
                        <Link
                          href={`/${owner}/${repo}/rework/${h.issue_number}`}
                          className="inline-flex"
                          aria-label={`Inspect rework for issue #${h.issue_number}`}
                        >
                          <ChevronRight className="h-4 w-4 text-muted-foreground" />
                        </Link>
                      </TableCell>
                    </TableRow>
                  ))}
          </TableBody>
        </Table>
      )}

      {!isLoading && !isError && hotspots.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {data?.total ?? hotspots.length} hotspot
          {(data?.total ?? hotspots.length) === 1 ? '' : 's'}
        </p>
      )}
    </div>
  );
}
