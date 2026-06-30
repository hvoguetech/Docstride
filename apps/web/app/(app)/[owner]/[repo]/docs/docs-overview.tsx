'use client';

/**
 * Docs landing overview — replaces the old main list (which duplicated the explorer tree).
 * Surfaces the governed signals we already compute (specs-overview): recently updated,
 * specs that need attention (draft/in_review, low quality, incomplete ACs), and a readiness
 * breakdown. Browsing lives in the left tree; this side is for insight + jumping in.
 */

import Link from 'next/link';
import { useApiQuery } from '@/lib/api-query';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Loader2, FileText, Lock, AlertTriangle, Clock } from 'lucide-react';

interface SpecRow {
  id: string; title: string; readiness: string; is_locked: boolean;
  ac_met: number; ac_total: number; quality_aggregate: number | null; updated_at: string | null;
}

const READINESS: Record<string, { label: string; color: string }> = {
  draft: { label: 'Draft', color: '#94A3B8' },
  in_review: { label: 'In Review', color: '#F59E0B' },
  needs_rework: { label: 'Needs Rework', color: '#EF4444' },
  agent_ready: { label: 'Agent Ready', color: '#3B82F6' },
  in_progress: { label: 'In Progress', color: '#8B5CF6' },
  done: { label: 'Done', color: '#10B981' },
};
const rcfg = (k: string) => READINESS[k] ?? { label: k, color: '#94A3B8' };
const qColor = (s: number) => (s >= 75 ? '#10B981' : s >= 50 ? '#F59E0B' : '#EF4444');

function needsAttention(s: SpecRow): string | null {
  if (['draft', 'in_review', 'needs_rework'].includes(s.readiness)) return rcfg(s.readiness).label;
  if (s.quality_aggregate != null && s.quality_aggregate < 50) return `Low quality (${s.quality_aggregate})`;
  if (s.ac_total > 0 && s.ac_met < s.ac_total) return `ACs ${s.ac_met}/${s.ac_total}`;
  return null;
}

export function DocsOverview({ owner, repo }: { owner: string; repo: string }) {
  const { data, isLoading } = useApiQuery<SpecRow[]>(
    ['specs-overview', owner, repo], `/repos/${owner}/${repo}/documents/specs-overview`);

  if (isLoading) {
    return <div className="flex items-center justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
  }
  const rows = data ?? [];
  if (rows.length === 0) {
    return (
      <div className="flex flex-col items-center text-center py-16">
        <div className="h-12 w-12 rounded-full bg-muted flex items-center justify-center mb-3"><FileText className="h-6 w-6 text-muted-foreground" /></div>
        <p className="text-sm text-muted-foreground">No documents yet. Use “New Document” to create one.</p>
      </div>
    );
  }

  const recent = rows.slice(0, 8); // specs-overview is ordered by updated_at desc
  const attention = rows.map((s) => ({ s, why: needsAttention(s) })).filter((x) => x.why).slice(0, 8);

  // Readiness breakdown.
  const counts: Record<string, number> = {};
  for (const s of rows) counts[s.readiness] = (counts[s.readiness] || 0) + 1;
  const order = ['draft', 'in_review', 'needs_rework', 'agent_ready', 'in_progress', 'done'];

  const docHref = (id: string) => `/${owner}/${repo}/docs/${id}`;

  const Row = ({ s, badge }: { s: SpecRow; badge?: React.ReactNode }) => {
    const cfg = rcfg(s.readiness);
    return (
      <Link href={docHref(s.id)} className="flex items-center gap-2 px-3 py-2 hover:bg-muted/50 transition-colors">
        <FileText className="h-4 w-4 text-blue-400 shrink-0" />
        {s.is_locked && <Lock className="h-3 w-3 text-amber-500 shrink-0" />}
        <span className="flex-1 text-sm truncate">{s.title}</span>
        {badge}
        <Badge variant="outline" className="text-[10px] shrink-0" style={{ borderColor: cfg.color, color: cfg.color }}>{cfg.label}</Badge>
        {s.quality_aggregate != null && (
          <Badge variant="outline" className="text-[10px] shrink-0" style={{ borderColor: qColor(s.quality_aggregate), color: qColor(s.quality_aggregate) }}>{s.quality_aggregate}</Badge>
        )}
      </Link>
    );
  };

  return (
    <div className="space-y-6">
      {/* Readiness breakdown */}
      <div className="flex flex-wrap gap-2">
        {order.filter((k) => counts[k]).map((k) => {
          const cfg = rcfg(k);
          return (
            <div key={k} className="flex items-center gap-1.5 rounded-md border px-2.5 py-1.5">
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: cfg.color }} />
              <span className="text-xs text-muted-foreground">{cfg.label}</span>
              <span className="text-sm font-semibold">{counts[k]}</span>
            </div>
          );
        })}
        <div className="flex items-center gap-1.5 rounded-md border px-2.5 py-1.5">
          <span className="text-xs text-muted-foreground">Total</span>
          <span className="text-sm font-semibold">{rows.length}</span>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        {/* Needs attention */}
        <div>
          <h2 className="text-sm font-semibold mb-2 flex items-center gap-1.5">
            <AlertTriangle className="h-4 w-4 text-amber-500" /> Needs attention
          </h2>
          <Card>
            <CardContent className="p-0 divide-y">
              {attention.length === 0 ? (
                <p className="text-xs text-muted-foreground p-3">Nothing flagged — specs look in good shape.</p>
              ) : attention.map(({ s, why }) => (
                <Row key={s.id} s={s} badge={<span className="text-[10px] text-amber-600 shrink-0">{why}</span>} />
              ))}
            </CardContent>
          </Card>
        </div>

        {/* Recently updated */}
        <div>
          <h2 className="text-sm font-semibold mb-2 flex items-center gap-1.5">
            <Clock className="h-4 w-4 text-muted-foreground" /> Recently updated
          </h2>
          <Card>
            <CardContent className="p-0 divide-y">
              {recent.map((s) => <Row key={s.id} s={s} />)}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
