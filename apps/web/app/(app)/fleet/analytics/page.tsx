'use client';

// Run analytics dashboard (atlas #237 → epic #233). Aggregate view of run
// effectiveness / efficiency / reliability across the caller's runs. Reads
// GET /api/v1/runs/analytics (tenant-scoped, SQL group-by over AgentRun columns).
//
// dataviz method: single-hue magnitude bars (no legend for one series), a table
// beside the charts as the data view, recessive tracks, dark-aware, direct value
// labels. Cost/tokens and cache-hit are separate charts (never a dual axis).

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Loader2, AlertTriangle, BarChart3, ArrowLeft } from 'lucide-react';

interface StatusStat { status: string; count: number }
interface ModelStat {
  model: string;
  runs: number;
  total_tokens: number;
  total_cost: number;
  avg_turns: number | null;
  cache_hit_ratio: number;
}
interface ReworkStat { issue_id: string; issue_number: number | null; attempts: number }
interface ToolErrStat { tool_name: string; errors: number }
interface Analytics {
  window_days: number;
  summary: {
    runs: number;
    issues: number;
    total_tokens: number;
    total_cost: number;
    avg_tokens: number;
    avg_turns: number | null;
    cache_hit_ratio: number;
    error_runs: number;
    avg_duration_sec: number | null;
  };
  by_status: StatusStat[];
  by_model: ModelStat[];
  attempts_per_issue: {
    avg: number;
    histogram: { '1': number; '2': number; '3+': number };
    top_rework: ReworkStat[];
  };
  errors_by_tool: ToolErrStat[];
}

const WINDOWS = [7, 30, 90];

function num(x: number): string {
  return x.toLocaleString();
}
function pct(x: number): string {
  return `${Math.round(x * 100)}%`;
}
function usd(x: number): string {
  return x >= 1 ? `$${x.toFixed(2)}` : `$${x.toFixed(3)}`;
}
function dur(sec: number | null): string {
  if (sec == null) return '—';
  if (sec < 60) return `${Math.round(sec)}s`;
  if (sec < 3600) return `${Math.round(sec / 60)}m`;
  return `${(sec / 3600).toFixed(1)}h`;
}

export default function RunAnalyticsPage() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<Analytics | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    apiFetch<Analytics>(`/runs/analytics?days=${days}`)
      .then((d) => {
        if (!cancelled) setData(d);
      })
      .catch((e: any) => {
        if (!cancelled) setError(e?.message || 'Failed to load run analytics.');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [days]);

  const s = data?.summary;
  const hist = data?.attempts_per_issue.histogram;
  const hasRuns = (s?.runs ?? 0) > 0;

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
            <BarChart3 className="h-5 w-5" /> Run analytics
          </h1>
          <p className="text-sm text-muted-foreground">
            Effectiveness, cost and reliability across your agents&rsquo; runs, last{' '}
            {data?.window_days ?? days} days.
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

      {/* Summary tiles */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Tile label="Runs" value={num(s?.runs ?? 0)} />
        <Tile label="Issues worked" value={num(s?.issues ?? 0)} />
        <Tile label="Total cost" value={usd(s?.total_cost ?? 0)} />
        <Tile label="Cache-hit" value={pct(s?.cache_hit_ratio ?? 0)} />
        <Tile label="Avg turns/run" value={s?.avg_turns != null ? String(s.avg_turns) : '—'} />
        <Tile
          label="Error runs"
          value={num(s?.error_runs ?? 0)}
          tone={(s?.error_runs ?? 0) > 0 ? 'danger' : 'default'}
        />
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {error}
        </div>
      )}

      {loading && (
        <div className="flex items-center justify-center py-16 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading run analytics…
        </div>
      )}

      {!loading && !error && !hasRuns && (
        <div className="flex flex-col items-center justify-center py-16 text-center">
          <BarChart3 className="mb-4 h-12 w-12 text-muted-foreground/40" />
          <h3 className="text-lg font-medium text-muted-foreground">No runs yet</h3>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground/60">
            Once your agents run, their outcomes, cost and rework will be aggregated here.
          </p>
        </div>
      )}

      {!loading && !error && hasRuns && data && (
        <>
          <div className="grid gap-3 lg:grid-cols-2">
            <Bars
              title="Runs by outcome"
              data={data.by_status.map((r) => ({ label: r.status, value: r.count }))}
            />
            <Bars
              title="Attempts per issue (rework)"
              data={[
                { label: '1 attempt', value: hist?.['1'] ?? 0 },
                { label: '2 attempts', value: hist?.['2'] ?? 0 },
                { label: '3+ attempts', value: hist?.['3+'] ?? 0 },
              ]}
              hint={`avg ${data.attempts_per_issue.avg} runs per issue`}
            />
            <Bars
              title="Cost by model (USD)"
              data={data.by_model.map((m) => ({ label: m.model, value: m.total_cost }))}
              fmt={usd}
            />
            <Bars
              title="Errors by tool"
              data={data.errors_by_tool.map((t) => ({ label: t.tool_name, value: t.errors }))}
            />
          </div>

          {/* By-model table — the data view beside the charts */}
          <Card>
            <CardContent className="p-0">
              <div className="border-b px-4 py-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                By model
              </div>
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="px-4 py-2 font-medium">Model</th>
                    <th className="px-4 py-2 text-right font-medium">Runs</th>
                    <th className="px-4 py-2 text-right font-medium">Tokens</th>
                    <th className="px-4 py-2 text-right font-medium">Cost</th>
                    <th className="px-4 py-2 text-right font-medium">Avg turns</th>
                    <th className="px-4 py-2 text-right font-medium">Cache-hit</th>
                  </tr>
                </thead>
                <tbody>
                  {data.by_model.map((m) => (
                    <tr key={m.model} className="border-b last:border-0">
                      <td className="px-4 py-2 font-mono text-xs">{m.model}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{num(m.runs)}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{num(m.total_tokens)}</td>
                      <td className="px-4 py-2 text-right tabular-nums">{usd(m.total_cost)}</td>
                      <td className="px-4 py-2 text-right tabular-nums">
                        {m.avg_turns != null ? m.avg_turns : '—'}
                      </td>
                      <td className="px-4 py-2 text-right tabular-nums">{pct(m.cache_hit_ratio)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </CardContent>
          </Card>

          {/* Top rework issues */}
          {data.attempts_per_issue.top_rework.length > 0 && (
            <Card>
              <CardContent className="p-0">
                <div className="border-b px-4 py-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                  Most-reworked issues (≥2 runs)
                </div>
                <table className="w-full text-sm">
                  <tbody>
                    {data.attempts_per_issue.top_rework.map((r) => (
                      <tr key={r.issue_id} className="border-b last:border-0">
                        <td className="px-4 py-2">
                          {r.issue_number != null ? (
                            <span className="font-mono text-xs">#{r.issue_number}</span>
                          ) : (
                            <span className="text-xs text-muted-foreground">(unlinked)</span>
                          )}
                        </td>
                        <td className="px-4 py-2 text-right tabular-nums">{r.attempts} runs</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  );
}

function Tile({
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

// Single-series magnitude bars (dataviz: one hue, rounded data-ends, recessive
// track, direct value labels, no legend; the tables above/below are the data view).
function Bars({
  title,
  data,
  fmt,
  hint,
}: {
  title: string;
  data: { label: string; value: number }[];
  fmt?: (v: number) => string;
  hint?: string;
}) {
  const max = Math.max(1, ...data.map((d) => d.value));
  const f = fmt ?? ((v: number) => v.toLocaleString());
  return (
    <Card>
      <CardContent className="py-4">
        <div className="mb-3 flex items-baseline justify-between">
          <h3 className="text-sm font-medium text-muted-foreground">{title}</h3>
          {hint && <span className="text-xs text-muted-foreground/60">{hint}</span>}
        </div>
        {data.length === 0 ? (
          <p className="text-xs text-muted-foreground">No data.</p>
        ) : (
          <div className="space-y-2">
            {data.map((d) => (
              <div
                key={d.label}
                className="flex items-center gap-2 text-xs"
                title={`${d.label}: ${f(d.value)}`}
              >
                <span className="w-28 shrink-0 truncate font-mono text-foreground">{d.label}</span>
                <div className="relative h-4 flex-1 overflow-hidden rounded bg-muted">
                  <div
                    className="absolute inset-y-0 left-0 rounded bg-primary/70"
                    style={{ width: `${Math.max(2, (d.value / max) * 100)}%` }}
                  />
                </div>
                <span className="w-16 shrink-0 text-right tabular-nums text-muted-foreground">
                  {f(d.value)}
                </span>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
