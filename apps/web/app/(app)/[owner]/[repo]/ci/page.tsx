'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  ShieldCheck,
  Loader2,
  AlertTriangle,
  ChevronRight,
  Zap,
} from 'lucide-react';

interface TestCaseStat {
  test_case_id: string;
  file_path: string;
  class_name?: string | null;
  test_name: string;
  params?: string | null;
  identifier: string;
  run_count: number;
  fail_count: number;
  fail_rate: number;
  same_commit_flaky: boolean;
  last_seen_at?: string | null;
}

function failRateColor(rate: number): string {
  if (rate >= 0.5) return '#EF4444';
  if (rate > 0) return '#F59E0B';
  return '#10B981';
}

export default function CIReportPage() {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();
  const [flakyOnly, setFlakyOnly] = useState(false);

  const qs = new URLSearchParams();
  if (flakyOnly) qs.set('flaky_only', 'true');
  qs.set('limit', '200');

  const { data, isLoading, isError, error, refetch, isFetching } = useQuery<TestCaseStat[]>({
    queryKey: ['ci-test-cases', owner, repo, flakyOnly],
    queryFn: () => apiFetch<TestCaseStat[]>(`/repos/${owner}/${repo}/ci/test-cases?${qs.toString()}`),
  });

  const rows = data ?? [];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold">
            <ShieldCheck className="h-6 w-6" />
            CI Quality Gates
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Test-case failure history across CI runs. Flag flaky tests (passed and failed on the same commit).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant={flakyOnly ? 'secondary' : 'outline'}
            size="sm"
            className="gap-1.5"
            onClick={() => setFlakyOnly((v) => !v)}
          >
            <Zap className="h-4 w-4" />
            {flakyOnly ? 'Showing flaky only' : 'Flaky only'}
          </Button>
          <Button variant="ghost" size="sm" onClick={() => refetch()} disabled={isFetching}>
            {isFetching ? <Loader2 className="h-4 w-4 animate-spin" /> : '↻'}
          </Button>
        </div>
      </div>

      {isLoading && (
        <div className="flex items-center justify-center py-16 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" />
          Loading test cases…
        </div>
      )}

      {isError && (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {(error as Error)?.message || 'Failed to load test cases'}
        </div>
      )}

      {!isLoading && !isError && rows.length === 0 && (
        <div className="flex flex-col items-center justify-center py-16 text-center">
          <ShieldCheck className="mb-4 h-12 w-12 text-muted-foreground/40" />
          <h3 className="text-lg font-medium text-muted-foreground">No test results yet</h3>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground/60">
            {flakyOnly
              ? 'No flaky tests detected.'
              : 'Test results appear here once a CI run reports to /api/ci/runs.'}
          </p>
        </div>
      )}

      {!isLoading && !isError && rows.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs text-muted-foreground">Showing {rows.length} test case(s)</p>
          {rows.map((tc) => (
            <Link
              key={tc.test_case_id}
              href={`/${owner}/${repo}/ci/test-cases/${tc.test_case_id}`}
              className="block"
            >
              <Card className="transition-colors hover:border-primary/50 hover:bg-accent/40">
                <CardContent className="flex items-center gap-4 py-3">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="truncate font-mono text-sm font-medium">
                        {tc.class_name ? `${tc.class_name}::` : ''}
                        {tc.test_name}
                        {tc.params ? `[${tc.params}]` : ''}
                      </span>
                      {tc.same_commit_flaky && (
                        <Badge
                          variant="outline"
                          className="gap-1 border-amber-400 text-[10px] text-amber-600"
                          title="Passed and failed on the same commit"
                        >
                          <Zap className="h-3 w-3" />
                          flaky
                        </Badge>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
                      <span className="truncate font-mono">{tc.file_path}</span>
                      <span>{tc.run_count} runs</span>
                      <span>{tc.fail_count} failed</span>
                    </div>
                  </div>
                  <Badge
                    variant="outline"
                    className="shrink-0 font-mono text-[11px]"
                    style={{ borderColor: failRateColor(tc.fail_rate), color: failRateColor(tc.fail_rate) }}
                    title="Failure rate"
                  >
                    {(tc.fail_rate * 100).toFixed(0)}%
                  </Badge>
                  <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />
                </CardContent>
              </Card>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
