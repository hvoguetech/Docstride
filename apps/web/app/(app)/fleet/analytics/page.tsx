'use client';

// Telemetry Analytics dashboard (atlas #262 → spec c00b6056). Trends, breakdowns and a
// per-agent leaderboard over agent-run telemetry, with click-through drill-down. Reads the
// tenant-scoped aggregation endpoints: /runs/analytics (KPIs), /runs/timeseries (IST-bucketed
// trends) and /runs/pivot (breakdowns + leaderboard). Filters live in the URL (shareable).

import { useEffect, useMemo, useState } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useApiQuery } from '@/lib/api-query';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { BarChart3, X } from 'lucide-react';
import { RepoStats } from '@/components/shell/repo-page';
import { FleetPage } from '../fleet-page';
import {
  ChartCard,
  TrendChart,
  BreakdownBars,
  fmtValue,
  type Point,
  type Row,
  type ValueKind,
} from '@/components/charts/analytics-charts';

interface Summary {
  runs: number;
  issues: number;
  total_cost: number;
  cache_hit_ratio: number;
  avg_turns: number | null;
  error_runs: number;
}
interface AnalyticsResp {
  summary: Summary;
}
interface SeriesResp {
  series: Point[];
}
interface PivotResp {
  rows: Row[];
}

// A drillable dimension → the endpoint filter param it maps to.
const DIM_PARAM: Record<string, string> = {
  repository: 'repository_id',
  model: 'model',
  agent: 'agent',
  status: 'status',
};

const LEADER_METRICS: { value: string; label: string; kind: ValueKind }[] = [
  { value: 'cost', label: 'Cost', kind: 'usd' },
  { value: 'runs', label: 'Runs', kind: 'count' },
  { value: 'error_rate', label: 'Error rate', kind: 'ratio' },
  { value: 'churn_rate', label: 'Churn rate', kind: 'ratio' },
];

export default function TelemetryAnalyticsPage() {
  const sp = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();

  const days = Number(sp.get('days') ?? 30);
  const interval = sp.get('interval') ?? 'day';
  const dim = sp.get('dim');
  const val = sp.get('val');
  const lbl = sp.get('lbl');
  const [leaderMetric, setLeaderMetric] = useState('cost');

  // recharts wants a sized container — render after mount to avoid SSR zero-size churn.
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  const setParams = (next: Record<string, string | null>) => {
    const p = new URLSearchParams(sp.toString());
    for (const [k, v] of Object.entries(next)) {
      if (v == null) p.delete(k);
      else p.set(k, v);
    }
    router.replace(`${pathname}?${p.toString()}`);
  };

  // Active drill filter → query-string fragment shared by every endpoint.
  const filterQS = useMemo(() => {
    if (dim && val && DIM_PARAM[dim]) return `&${DIM_PARAM[dim]}=${encodeURIComponent(val)}`;
    return '';
  }, [dim, val]);

  const base = `days=${days}${filterQS}`;
  const drill = (d: string) => (key: string, label: string) =>
    setParams({ dim: d, val: key, lbl: label });

  // KPIs (respect the active filter + window).
  const { data: analytics } = useApiQuery<AnalyticsResp>(
    ['analytics', 'summary', base],
    `/runs/analytics?${base}`,
  );
  const s = analytics?.summary;

  // Trends. `use`-prefixed so the rules-of-hooks lint is satisfied; called
  // unconditionally in a fixed order every render.
  const useTrend = (metric: string) =>
    useApiQuery<SeriesResp>(
      ['analytics', 'ts', metric, interval, base],
      `/runs/timeseries?metric=${metric}&interval=${interval}&${base}`,
    );
  const runsTs = useTrend('runs');
  const costTs = useTrend('cost');
  const errTs = useTrend('error_rate');
  const tokTs = useTrend('tokens');

  // Breakdowns + leaderboard.
  const usePivot = (metric: string, dimension: string, key: string) =>
    useApiQuery<PivotResp>(
      ['analytics', 'pivot', metric, dimension, key, base],
      `/runs/pivot?metric=${metric}&dimension=${dimension}&${base}`,
    );
  const byModel = usePivot('cost', 'model', 'model');
  const byStatus = usePivot('runs', 'status', 'status');
  const byTool = usePivot('runs', 'tool', 'tool');
  const byRepo = usePivot('runs', 'repository', 'repository');
  const leaderboard = usePivot(leaderMetric, 'agent', `agent-${leaderMetric}`);

  const tickFmt = (iso: string): string => {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    if (interval === 'hour') return d.toLocaleTimeString([], { hour: '2-digit' });
    return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
  };

  const leaderKind = LEADER_METRICS.find((m) => m.value === leaderMetric)?.kind ?? 'count';

  return (
    <FleetPage
      icon={BarChart3}
      title="Telemetry analytics"
      description={<>Trends, breakdowns and per-agent leaderboard across your agents&rsquo; runs — bucketed in IST.</>}
      actions={
        <>
          <Select value={String(days)} onValueChange={(v) => setParams({ days: v })}>
            <SelectTrigger aria-label="Time window" className="h-8 w-[130px] text-[12.5px]">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="7">Last 7 days</SelectItem>
              <SelectItem value="30">Last 30 days</SelectItem>
              <SelectItem value="90">Last 90 days</SelectItem>
              <SelectItem value="365">Last 365 days</SelectItem>
            </SelectContent>
          </Select>
          <Select value={interval} onValueChange={(v) => setParams({ interval: v })}>
            <SelectTrigger aria-label="Interval" className="h-8 w-[110px] text-[12.5px]">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="hour">Hourly</SelectItem>
              <SelectItem value="day">Daily</SelectItem>
              <SelectItem value="week">Weekly</SelectItem>
            </SelectContent>
          </Select>
        </>
      }
    >
      {/* Active drill filter */}
      {dim && val && (
        <div className="mb-3 flex items-center gap-2 text-[12.5px]">
          <span className="text-muted-foreground">Filtered by</span>
          <button
            onClick={() => setParams({ dim: null, val: null, lbl: null })}
            className="inline-flex items-center gap-1 rounded-full border bg-muted/50 px-2.5 py-0.5 text-xs hover:bg-muted"
          >
            <span className="font-medium">{dim}</span>
            <span className="font-mono text-muted-foreground">{lbl || val}</span>
            <X className="h-3 w-3" />
          </button>
        </div>
      )}

      {/* KPIs */}
      <RepoStats
        items={[
          { label: 'Runs', value: fmtValue(s?.runs ?? 0, 'count') },
          { label: 'Issues worked', value: fmtValue(s?.issues ?? 0, 'count') },
          { label: 'Total cost', value: fmtValue(s?.total_cost ?? 0, 'usd') },
          { label: 'Cache-hit', value: fmtValue(s?.cache_hit_ratio ?? 0, 'ratio') },
          { label: 'Avg turns/run', value: s?.avg_turns != null ? String(s.avg_turns) : '—' },
          {
            label: 'Error runs',
            value: fmtValue(s?.error_runs ?? 0, 'count'),
            tone: (s?.error_runs ?? 0) > 0 ? 'text-red-600 dark:text-red-400' : undefined,
          },
        ]}
      />

      {!mounted ? (
        <div className="h-64 animate-pulse rounded-xl bg-muted/40" />
      ) : (
        <>
          {/* Trends */}
          <div className="mb-3 grid gap-3 lg:grid-cols-2">
            <ChartCard title="Runs over time">
              <TrendChart data={runsTs.data?.series ?? []} kind="count" tickFmt={tickFmt} />
            </ChartCard>
            <ChartCard title="Cost over time">
              <TrendChart data={costTs.data?.series ?? []} kind="usd" tickFmt={tickFmt} />
            </ChartCard>
            <ChartCard title="Error rate over time">
              <TrendChart data={errTs.data?.series ?? []} kind="ratio" tickFmt={tickFmt} />
            </ChartCard>
            <ChartCard title="Tokens over time">
              <TrendChart data={tokTs.data?.series ?? []} kind="int" tickFmt={tickFmt} />
            </ChartCard>
          </div>

          {/* Breakdowns */}
          <div className="grid gap-3 lg:grid-cols-2">
            <ChartCard title="Cost by model" hint="click a bar to filter">
              <BreakdownBars data={byModel.data?.rows ?? []} kind="usd" onSelect={drill('model')} />
            </ChartCard>
            <ChartCard title="Runs by status" hint="click a bar to filter">
              <BreakdownBars data={byStatus.data?.rows ?? []} kind="count" onSelect={drill('status')} />
            </ChartCard>
            <ChartCard title="Calls by tool">
              <BreakdownBars data={byTool.data?.rows ?? []} kind="count" />
            </ChartCard>
            <ChartCard title="Runs by repository" hint="click a bar to filter">
              <BreakdownBars
                data={byRepo.data?.rows ?? []}
                kind="count"
                onSelect={drill('repository')}
              />
            </ChartCard>
            <ChartCard
              title="Leaderboard — by agent"
              hint="click a bar to filter"
              right={
                <Select value={leaderMetric} onValueChange={setLeaderMetric}>
                  <SelectTrigger aria-label="Leaderboard metric" className="h-7 w-[120px] text-xs">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {LEADER_METRICS.map((m) => (
                      <SelectItem key={m.value} value={m.value}>
                        {m.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              }
            >
              <BreakdownBars
                data={leaderboard.data?.rows ?? []}
                kind={leaderKind}
                onSelect={drill('agent')}
              />
            </ChartCard>
          </div>
        </>
      )}
    </FleetPage>
  );
}
