'use client';

import { useParams } from 'next/navigation';
import Link from 'next/link';
import { useApiQuery } from '@/lib/api-query';
import { Badge } from '@/components/ui/badge';
import { Loader2, Lock, FileText, LayoutGrid } from 'lucide-react';
import { SpecRowActions } from './spec-row-actions';

interface SpecRow {
  id: string;
  title: string;
  readiness: string;
  is_locked: boolean;
  ac_met: number;
  ac_total: number;
  pct_enforced: number | null;
  quality_aggregate: number | null;
  updated_at: string | null;
}

// Readiness columns in lifecycle order (the board groups by these).
const READINESS = [
  { key: 'draft', label: 'Draft', color: '#94A3B8' },
  { key: 'in_review', label: 'In Review', color: '#F59E0B' },
  { key: 'needs_rework', label: 'Needs Rework', color: '#EF4444' },
  { key: 'agent_ready', label: 'Agent Ready', color: '#3B82F6' },
  { key: 'in_progress', label: 'In Progress', color: '#8B5CF6' },
  { key: 'done', label: 'Done', color: '#10B981' },
] as const;

const readinessCfg = (k: string) => READINESS.find((r) => r.key === k) ?? { key: k, label: k, color: '#94A3B8' };
const qualityColor = (s: number) => (s >= 75 ? '#10B981' : s >= 50 ? '#F59E0B' : '#EF4444');

function ACBar({ met, total }: { met: number; total: number }) {
  if (total === 0) return <span className="text-xs text-muted-foreground/60">—</span>;
  const pct = Math.round((met / total) * 100);
  return (
    <div className="flex items-center gap-1.5">
      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-muted">
        <div className="h-full rounded-full bg-green-500" style={{ width: `${pct}%` }} />
      </div>
      <span className="text-[11px] text-muted-foreground">{met}/{total}</span>
    </div>
  );
}

function EnforcedBadge({ pct }: { pct: number | null }) {
  if (pct == null) return <span className="text-xs text-muted-foreground/60">—</span>;
  const color = pct >= 75 ? '#10B981' : pct >= 40 ? '#F59E0B' : '#EF4444';
  return (
    <Badge variant="outline" className="text-[11px] tabular-nums" style={{ borderColor: color, color }} title="Requirements enforced: passing test with teeth, merged to trunk">
      {pct}%
    </Badge>
  );
}

function QualityBadge({ score }: { score: number | null }) {
  if (score == null) return <span className="text-xs text-muted-foreground/60">—</span>;
  return (
    <Badge variant="outline" className="text-[11px]" style={{ borderColor: qualityColor(score), color: qualityColor(score) }}>
      {score}
    </Badge>
  );
}

export default function SpecsPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const { owner, repo } = params;

  const { data: specs, isLoading } = useApiQuery<SpecRow[]>(
    ['specs-overview', owner, repo],
    `/repos/${owner}/${repo}/documents/specs-overview`,
  );

  const rows = specs ?? [];

  const docHref = (id: string) => `/${owner}/${repo}/docs/${id}`;

  return (
    <div className="bg-background">
      {/* Same header sizes and spacing as the Specs page: no extra inset (the layout pads the sides
          and top), 2xl title with an icon, sm subtitle 4px below, 24px down to the board. */}
      <div className="container mx-auto px-0 pb-6 space-y-6">
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="flex items-center gap-2 text-2xl font-bold">
              <LayoutGrid className="h-6 w-6 shrink-0 text-muted-foreground" />
              <span>Specs Board</span>
            </h1>
            <p className="mt-1 truncate text-sm text-muted-foreground">
              {rows.length} spec{rows.length === 1 ? '' : 's'} · readiness, acceptance-criteria coverage &amp; quality.
              {' '}<span className="text-muted-foreground/70">Uploaded files and folders aren&apos;t shown here.</span>
            </p>
          </div>
        </div>

        {isLoading ? (
          <div className="flex items-center justify-center py-16">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        ) : rows.length === 0 ? (
          <div className="flex flex-col items-center text-center py-16">
            <div className="h-12 w-12 rounded-full bg-muted flex items-center justify-center mb-3">
              <FileText className="h-6 w-6 text-muted-foreground" />
            </div>
            <p className="text-sm text-muted-foreground">No specs yet. Create one from the Docs tab.</p>
          </div>
        ) : (
          /* Board only — the table view and the Table/Board switch were removed. The board fills the
             rest of the window; each column scrolls on its own (scrollbar hidden) when its cards don't fit. */
          <div className="grid h-[calc(100vh-14rem)] min-h-[320px] grid-flow-col auto-cols-[minmax(220px,1fr)] gap-3 overflow-x-auto pb-2">
            {READINESS.map((col) => {
              const items = rows.filter((s) => s.readiness === col.key);
              return (
                <div key={col.key} className="flex min-h-0 flex-col rounded-lg border bg-muted/20">
                  <div className="flex items-center justify-between px-3 py-2 border-b">
                    <span className="text-xs font-semibold" style={{ color: col.color }}>{col.label}</span>
                    <span className="text-[10px] text-muted-foreground">{items.length}</span>
                  </div>
                  <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
                    {items.map((s) => (
                      <div key={s.id} className="relative">
                        <Link href={docHref(s.id)}
                              className="block rounded-md border bg-background p-2 pr-8 hover:bg-muted/40 transition-colors">
                          <div className="flex items-center gap-1.5">
                            {s.is_locked && <Lock className="h-3 w-3 text-amber-500 shrink-0" />}
                            <span className="text-sm truncate">{s.title}</span>
                          </div>
                          <div className="flex items-center justify-between mt-1.5">
                            <ACBar met={s.ac_met} total={s.ac_total} />
                            <div className="flex items-center gap-1.5">
                              <EnforcedBadge pct={s.pct_enforced} />
                              <QualityBadge score={s.quality_aggregate} />
                            </div>
                          </div>
                        </Link>
                        <div className="absolute right-1 top-1">
                          <SpecRowActions owner={owner} repo={repo} spec={s} />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
