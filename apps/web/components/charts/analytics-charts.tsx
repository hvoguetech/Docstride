'use client';

// Reusable, theme-aware chart wrappers over recharts (atlas #262). One charting
// library, wrapped here so the app's charts stay consistent and swappable. Colors
// reference the app's CSS theme tokens so light/dark just work.

import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  BarChart,
  Bar,
  Cell,
} from 'recharts';

export type ValueKind = 'count' | 'int' | 'usd' | 'ratio' | 'sec';

export function fmtValue(v: number | null | undefined, kind: ValueKind = 'count'): string {
  if (v == null || Number.isNaN(v)) return '—';
  switch (kind) {
    case 'usd':
      return v >= 1 ? `$${v.toFixed(2)}` : `$${v.toFixed(3)}`;
    case 'ratio':
      return `${Math.round(v * 100)}%`;
    case 'sec':
      return v < 60 ? `${Math.round(v)}s` : v < 3600 ? `${Math.round(v / 60)}m` : `${(v / 3600).toFixed(1)}h`;
    default:
      return Math.round(v).toLocaleString();
  }
}

const PRIMARY = 'hsl(var(--primary))';
const MUTED = 'hsl(var(--muted-foreground))';
const BORDER = 'hsl(var(--border))';

const TOOLTIP_STYLE: React.CSSProperties = {
  background: 'hsl(var(--popover))',
  border: `1px solid ${BORDER}`,
  borderRadius: 8,
  fontSize: 12,
  color: 'hsl(var(--popover-foreground))',
};

function Empty() {
  return <p className="py-10 text-center text-xs text-muted-foreground">No data in this range.</p>;
}

export function ChartCard({
  title,
  hint,
  right,
  children,
}: {
  title: string;
  hint?: string;
  right?: React.ReactNode;
  children: React.ReactNode;
}) {
  // A bordered panel in the Issues style: title row, then the chart (no card shadow).
  return (
    <section className="rounded-xl border border-border bg-card">
      <div className="flex h-10 items-center justify-between gap-2 border-b border-border/70 px-4">
        <h3 className="text-[13px] font-semibold">{title}</h3>
        <div className="flex items-center gap-2">
          {hint && <span className="text-[11.5px] text-muted-foreground">{hint}</span>}
          {right}
        </div>
      </div>
      <div className="px-4 py-3">{children}</div>
    </section>
  );
}

export interface Point {
  bucket: string;
  value: number;
}

export function TrendChart({
  data,
  kind = 'count',
  tickFmt,
}: {
  data: Point[];
  kind?: ValueKind;
  tickFmt: (iso: string) => string;
}) {
  if (!data || data.length === 0) return <Empty />;
  const gradId = `fill-${kind}`;
  return (
    <ResponsiveContainer width="100%" height={200}>
      <AreaChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={PRIMARY} stopOpacity={0.35} />
            <stop offset="100%" stopColor={PRIMARY} stopOpacity={0.02} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke={BORDER} vertical={false} />
        <XAxis
          dataKey="bucket"
          tickFormatter={tickFmt}
          tick={{ fontSize: 11, fill: MUTED }}
          tickLine={false}
          axisLine={{ stroke: BORDER }}
          minTickGap={24}
        />
        <YAxis
          tickFormatter={(v) => fmtValue(v as number, kind)}
          tick={{ fontSize: 11, fill: MUTED }}
          tickLine={false}
          axisLine={false}
          width={46}
        />
        <Tooltip
          contentStyle={TOOLTIP_STYLE}
          labelFormatter={(l) => tickFmt(String(l))}
          formatter={(v: number | string) => [fmtValue(Number(v), kind), '']}
        />
        <Area type="monotone" dataKey="value" stroke={PRIMARY} strokeWidth={2} fill={`url(#${gradId})`} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export interface Row {
  key: string;
  label: string;
  value: number;
}

export function BreakdownBars({
  data,
  kind = 'count',
  onSelect,
}: {
  data: Row[];
  kind?: ValueKind;
  onSelect?: (key: string, label: string) => void;
}) {
  if (!data || data.length === 0) return <Empty />;
  const height = Math.max(120, data.length * 34 + 24);
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} layout="vertical" margin={{ top: 0, right: 44, bottom: 0, left: 8 }}>
        <CartesianGrid horizontal={false} stroke={BORDER} strokeDasharray="3 3" />
        <XAxis
          type="number"
          tickFormatter={(v) => fmtValue(v as number, kind)}
          tick={{ fontSize: 11, fill: MUTED }}
          tickLine={false}
          axisLine={false}
        />
        <YAxis
          type="category"
          dataKey="label"
          width={130}
          tick={{ fontSize: 11, fill: MUTED }}
          tickLine={false}
          axisLine={false}
        />
        <Tooltip
          cursor={{ fill: 'hsl(var(--muted))', opacity: 0.4 }}
          contentStyle={TOOLTIP_STYLE}
          formatter={(v: number | string) => [fmtValue(Number(v), kind), '']}
        />
        <Bar
          dataKey="value"
          radius={[0, 4, 4, 0]}
          cursor={onSelect ? 'pointer' : 'default'}
          onClick={(d: unknown) => {
            const row = d as Row | undefined;
            if (onSelect && row && row.key != null) onSelect(row.key, row.label);
          }}
        >
          {data.map((d, i) => (
            <Cell key={d.key} fill={PRIMARY} fillOpacity={0.45 + 0.5 * (1 - i / Math.max(1, data.length))} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
