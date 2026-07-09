'use client';

// Tool-call analytics dashboard (atlas #224) — aggregate view of what tools agents call
// across the caller's runs. Reads GET /api/v1/runs/tool-analytics (tenant-scoped).

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Loader2, AlertTriangle, Wrench, ArrowLeft } from 'lucide-react';

interface ToolStat {
  tool_name: string;
  calls: number;
  errors: number;
  error_rate: number;
  avg_duration_ms: number | null;
  tokens: number;
}
interface ToolAnalytics {
  window_days: number;
  summary: {
    total_calls: number;
    total_errors: number;
    error_rate: number;
    distinct_tools: number;
    total_tokens: number;
  };
  tools: ToolStat[];
}

const WINDOWS = [1, 7, 30];

function pct(x: number): string {
  return `${Math.round(x * 100)}%`;
}
function ms(x: number | null): string {
  if (x == null) return '—';
  if (x < 1000) return `${x}ms`;
  return `${(x / 1000).toFixed(1)}s`;
}
function num(x: number): string {
  return x.toLocaleString();
}

export default function ToolAnalyticsPage() {
  const [days, setDays] = useState(7);
  const [data, setData] = useState<ToolAnalytics | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    apiFetch<ToolAnalytics>(`/runs/tool-analytics?days=${days}`)
      .then((d) => {
        if (!cancelled) setData(d);
      })
      .catch((e: any) => {
        if (!cancelled) setError(e?.message || 'Failed to load tool analytics.');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [days]);

  const tools = data?.tools ?? [];
  const maxCalls = Math.max(1, ...tools.map((t) => t.calls));

  return (
    <div className="space-y-6 p-4 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <Link
            href="../"
            className="mb-1 inline-flex items-center gap-1 text-xs text-muted-foreground hover:underline"
          >
            <ArrowLeft className="h-3 w-3" /> Fleet
          </Link>
          <h1 className="flex items-center gap-2 text-xl font-semibold">
            <Wrench className="h-5 w-5" /> Tool analytics
          </h1>
          <p className="text-sm text-muted-foreground">
            Tool calls across your agents&rsquo; runs, last {data?.window_days ?? days} day
            {(data?.window_days ?? days) === 1 ? '' : 's'}.
          </p>
        </div>
        <div className="flex items-center gap-1">
          {WINDOWS.map((w) => (
            <Button
              key={w}
              size="sm"
              variant={w === days ? 'default' : 'outline'}
              onClick={() => setDays(w)}
            >
              {w}d
            </Button>
          ))}
        </div>
      </div>

      {/* Summary */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <SummaryTile label="Tool calls" value={num(data?.summary.total_calls ?? 0)} />
        <SummaryTile
          label="Error rate"
          value={pct(data?.summary.error_rate ?? 0)}
          tone={(data?.summary.error_rate ?? 0) > 0.1 ? 'danger' : 'default'}
        />
        <SummaryTile label="Distinct tools" value={num(data?.summary.distinct_tools ?? 0)} />
        <SummaryTile label="Tokens" value={num(data?.summary.total_tokens ?? 0)} />
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {error}
        </div>
      )}

      {loading && (
        <div className="flex items-center justify-center py-16 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading tool analytics…
        </div>
      )}

      {!loading && !error && tools.length === 0 && (
        <div className="flex flex-col items-center justify-center py-16 text-center">
          <Wrench className="mb-4 h-12 w-12 text-muted-foreground/40" />
          <h3 className="text-lg font-medium text-muted-foreground">No tool calls yet</h3>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground/60">
            Tool calls from your agents&rsquo; runs will be aggregated here.
          </p>
        </div>
      )}

      {!loading && !error && tools.length > 0 && (
        <div className="grid gap-3 lg:grid-cols-2">
          <BarChart
            title="Calls by tool"
            data={tools.slice(0, 8).map((t) => ({
              label: t.tool_name,
              value: t.calls,
              hint: `${t.tool_name}: ${num(t.calls)} calls · ${pct(t.error_rate)} errors`,
            }))}
          />
          <BarChart
            title="Tokens by tool"
            data={[...tools]
              .sort((a, b) => b.tokens - a.tokens)
              .slice(0, 8)
              .map((t) => ({ label: t.tool_name, value: t.tokens }))}
          />
        </div>
      )}

      {!loading && !error && tools.length > 0 && (
        <Card>
          <CardContent className="p-0">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                  <th className="px-4 py-2 font-medium">Tool</th>
                  <th className="px-4 py-2 text-right font-medium">Calls</th>
                  <th className="px-4 py-2 text-right font-medium">Errors</th>
                  <th className="px-4 py-2 text-right font-medium">Error rate</th>
                  <th className="px-4 py-2 text-right font-medium">Avg time</th>
                  <th className="px-4 py-2 text-right font-medium">Tokens</th>
                </tr>
              </thead>
              <tbody>
                {tools.map((t) => (
                  <tr key={t.tool_name} className="border-b last:border-0">
                    <td className="px-4 py-2">
                      <div className="font-mono text-xs">{t.tool_name}</div>
                      <div className="mt-1 h-1.5 w-full overflow-hidden rounded bg-muted">
                        <div
                          className="h-full rounded bg-primary/60"
                          style={{ width: `${(t.calls / maxCalls) * 100}%` }}
                        />
                      </div>
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">{num(t.calls)}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{num(t.errors)}</td>
                    <td
                      className={`px-4 py-2 text-right tabular-nums ${
                        t.error_rate > 0.1 ? 'text-red-600 dark:text-red-400' : ''
                      }`}
                    >
                      {pct(t.error_rate)}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums">{ms(t.avg_duration_ms)}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{num(t.tokens)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function SummaryTile({
  label,
  value,
  tone = 'default',
}: {
  label: string;
  value: string;
  tone?: 'default' | 'danger';
}) {
  return (
    <Card>
      <CardContent className="py-3">
        <div className="text-xs uppercase tracking-wide text-muted-foreground">{label}</div>
        <div
          className={`mt-1 text-2xl font-semibold tabular-nums ${
            tone === 'danger' ? 'text-red-600 dark:text-red-400' : ''
          }`}
        >
          {value}
        </div>
      </CardContent>
    </Card>
  );
}

// Single-series magnitude bars (dataviz: single hue, rounded, direct value labels, no
// legend, muted recessive track, native hover; the table beside it is the data view).
function BarChart({
  title,
  data,
  formatValue,
}: {
  title: string;
  data: { label: string; value: number; hint?: string }[];
  formatValue?: (v: number) => string;
}) {
  const max = Math.max(1, ...data.map((d) => d.value));
  const fmt = formatValue ?? ((v: number) => v.toLocaleString());
  return (
    <Card>
      <CardContent className="py-4">
        <h3 className="mb-3 text-sm font-medium text-muted-foreground">{title}</h3>
        {data.length === 0 ? (
          <p className="text-xs text-muted-foreground">No data.</p>
        ) : (
          <div className="space-y-2">
            {data.map((d) => (
              <div
                key={d.label}
                className="flex items-center gap-2 text-xs"
                title={d.hint || `${d.label}: ${fmt(d.value)}`}
              >
                <span className="w-24 shrink-0 truncate font-mono text-foreground">{d.label}</span>
                <div className="relative h-4 flex-1 overflow-hidden rounded bg-muted">
                  <div
                    className="absolute inset-y-0 left-0 rounded bg-primary/70"
                    style={{ width: `${Math.max(2, (d.value / max) * 100)}%` }}
                  />
                </div>
                <span className="w-16 shrink-0 text-right tabular-nums text-muted-foreground">
                  {fmt(d.value)}
                </span>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
