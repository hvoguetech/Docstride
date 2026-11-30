'use client';

// Tool-call analytics dashboard (atlas #224) — aggregate view of what tools agents call
// across the caller's runs. Reads GET /api/v1/runs/tool-analytics (tenant-scoped).

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from '@/components/ui/table';
import { Loader2, AlertTriangle, Wrench } from 'lucide-react';
import { RepoEmpty, RepoStats } from '@/components/shell/repo-page';
import { FleetPage, FleetPanel, FleetSegmented } from '../fleet-page';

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

  const windowDays = data?.window_days ?? days;

  return (
    <FleetPage
      icon={Wrench}
      title="Tool analytics"
      description={<>Tool calls across your agents&rsquo; runs, last {windowDays} day{windowDays === 1 ? '' : 's'}.</>}
      actions={
        <FleetSegmented label="Time window" options={WINDOWS.map((w) => ({ value: w, label: `${w}d` }))} value={days} onChange={setDays} />
      }
    >
      <RepoStats
        items={[
          { label: 'Tool calls', value: num(data?.summary.total_calls ?? 0) },
          {
            label: 'Error rate',
            value: pct(data?.summary.error_rate ?? 0),
            tone: (data?.summary.error_rate ?? 0) > 0.1 ? 'text-red-600 dark:text-red-400' : undefined,
          },
          { label: 'Distinct tools', value: num(data?.summary.distinct_tools ?? 0) },
          { label: 'Tokens', value: num(data?.summary.total_tokens ?? 0) },
        ]}
      />

      {error && (
        <div role="alert" className="mb-3 flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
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
        <RepoEmpty icon={Wrench} title="No tool calls yet">
          Tool calls from your agents&rsquo; runs will be aggregated here.
        </RepoEmpty>
      )}

      {!loading && !error && tools.length > 0 && (
        <div className="mb-4 grid gap-3 lg:grid-cols-2">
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
        <div className="overflow-hidden rounded-xl border border-border">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/30 hover:bg-muted/30">
                <TableHead className="h-9 text-[10.5px] font-semibold uppercase tracking-wide">Tool</TableHead>
                <TableHead className="h-9 text-right text-[10.5px] font-semibold uppercase tracking-wide">Calls</TableHead>
                <TableHead className="h-9 text-right text-[10.5px] font-semibold uppercase tracking-wide">Errors</TableHead>
                <TableHead className="h-9 text-right text-[10.5px] font-semibold uppercase tracking-wide">Error rate</TableHead>
                <TableHead className="h-9 text-right text-[10.5px] font-semibold uppercase tracking-wide">Avg time</TableHead>
                <TableHead className="h-9 text-right text-[10.5px] font-semibold uppercase tracking-wide">Tokens</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {tools.map((t) => (
                <TableRow key={t.tool_name} className="text-[13px]">
                  <TableCell>
                    <div className="font-mono text-xs">{t.tool_name}</div>
                    <div className="mt-1 h-1.5 w-full overflow-hidden rounded bg-muted">
                      <div className="h-full rounded bg-primary/60" style={{ width: `${(t.calls / maxCalls) * 100}%` }} />
                    </div>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{num(t.calls)}</TableCell>
                  <TableCell className="text-right tabular-nums">{num(t.errors)}</TableCell>
                  <TableCell className={`text-right tabular-nums ${t.error_rate > 0.1 ? 'text-destructive' : ''}`}>
                    {pct(t.error_rate)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{ms(t.avg_duration_ms)}</TableCell>
                  <TableCell className="text-right tabular-nums">{num(t.tokens)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </FleetPage>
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
    <FleetPanel title={title}>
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
    </FleetPanel>
  );
}
