'use client';

import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Loader2, AlertTriangle, ArrowLeft, ExternalLink } from 'lucide-react';

interface HistoryItem {
  result_id: string;
  ci_run_id: string;
  stage: string;
  scope: string;
  status: string;
  commit_sha?: string | null;
  duration_ms?: number | null;
  retries: number;
  failure_type?: string | null;
  failure_message?: string | null;
  github_run_url?: string | null;
  created_at: string;
}

const STATUS_COLORS: Record<string, string> = {
  passed: '#10B981',
  failed: '#EF4444',
  error: '#EF4444',
  skipped: '#94A3B8',
};

function fmt(value?: string | null): string {
  if (!value) return '—';
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString();
}

export default function TestCaseHistoryPage() {
  const { owner, repo, id } = useParams<{ owner: string; repo: string; id: string }>();

  const { data, isLoading, isError, error } = useQuery<HistoryItem[]>({
    queryKey: ['ci-test-case-history', owner, repo, id],
    queryFn: () => apiFetch<HistoryItem[]>(`/repos/${owner}/${repo}/ci/test-cases/${id}/history?limit=200`),
  });

  const rows = data ?? [];

  return (
    <div className="space-y-6">
      <div>
        <Link href={`/${owner}/${repo}/ci`}>
          <Button variant="ghost" size="sm" className="gap-1.5 -ml-2">
            <ArrowLeft className="h-4 w-4" />
            Back to CI
          </Button>
        </Link>
        <h1 className="mt-2 text-2xl font-bold">Test-case failure history</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Every run this test appeared in, newest first.
        </p>
      </div>

      {isLoading && (
        <div className="flex items-center justify-center py-16 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" />
          Loading history…
        </div>
      )}

      {isError && (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {(error as Error)?.message || 'Failed to load history'}
        </div>
      )}

      {!isLoading && !isError && rows.length === 0 && (
        <p className="py-16 text-center text-sm text-muted-foreground">No results recorded for this test case.</p>
      )}

      {!isLoading && !isError && rows.length > 0 && (
        <div className="space-y-2">
          {rows.map((h) => {
            const color = STATUS_COLORS[h.status] || '#94A3B8';
            return (
              <Card key={h.result_id}>
                <CardContent className="space-y-2 py-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge
                      variant="outline"
                      className="text-[11px] font-medium capitalize"
                      style={{ borderColor: color, color }}
                    >
                      {h.status}
                    </Badge>
                    <Badge variant="secondary" className="text-[10px]">{h.stage}</Badge>
                    <Badge variant="outline" className="text-[10px]">{h.scope}</Badge>
                    {h.commit_sha && (
                      <span className="font-mono text-xs text-muted-foreground">
                        {h.commit_sha.slice(0, 8)}
                      </span>
                    )}
                    <span className="text-xs text-muted-foreground">{fmt(h.created_at)}</span>
                    {h.github_run_url && (
                      <a
                        href={h.github_run_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="flex items-center gap-1 text-xs text-primary hover:underline"
                      >
                        run <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                  <div className="flex flex-wrap gap-x-4 text-xs text-muted-foreground">
                    {typeof h.duration_ms === 'number' && <span>{h.duration_ms} ms</span>}
                    {h.retries > 0 && <span>{h.retries} retries</span>}
                    {h.failure_type && <span className="text-red-600">{h.failure_type}</span>}
                  </div>
                  {h.failure_message && (
                    <pre className="overflow-x-auto rounded bg-muted/50 p-2 text-xs text-red-700 dark:text-red-300">
                      {h.failure_message}
                    </pre>
                  )}
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
