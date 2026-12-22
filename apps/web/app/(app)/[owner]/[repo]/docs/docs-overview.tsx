'use client';

/**
 * Docs landing overview — replaces the old main list (which duplicated the explorer tree).
 * Surfaces the governed signals we already compute (specs-overview): recently updated,
 * specs that need attention (draft/in_review, low quality, incomplete ACs), and a readiness
 * breakdown. Browsing lives in the left tree; this side is for insight + jumping in.
 */

import { useState } from 'react';
import Link from '@/components/app-link';
import { useRouter } from 'next/navigation';
import { useApiQuery } from '@/lib/api-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Loader2, FileText, Lock, Unlock, AlertTriangle, Clock, Rocket, Check, X } from 'lucide-react';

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
  const router = useRouter();
  const { data, isLoading } = useApiQuery<SpecRow[]>(
    ['specs-overview', owner, repo], `/repos/${owner}/${repo}/documents/specs-overview`);

  // Multi-select → "New release from specs".
  const [selectMode, setSelectMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [creating, setCreating] = useState(false);

  const toggle = (id: string) => setSelectedIds((prev) => {
    const next = new Set(prev);
    next.has(id) ? next.delete(id) : next.add(id);
    return next;
  });
  const exitSelect = () => { setSelectMode(false); setSelectedIds(new Set()); };
  const createReleaseFromSpecs = async () => {
    if (selectedIds.size === 0 || creating) return;
    setCreating(true);
    try {
      const rel = await apiFetch<{ id: string }>(`/repos/${owner}/${repo}/releases`, {
        method: 'POST',
        body: JSON.stringify({ spec_document_ids: Array.from(selectedIds) }),
      });
      exitSelect();
      router.push(`/${owner}/${repo}/releases/${rel.id}`);
    } catch { /* surfaced by staying on page */ }
    finally { setCreating(false); }
  };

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
      <Link href={docHref(s.id)} className="flex items-center gap-2 px-3 py-2 transition-colors hover:bg-muted/60">
        <FileText className="h-4 w-4 text-primary shrink-0" />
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

  // Selectable row for "New release from specs" mode. Only LOCKED (finalized) specs are
  // eligible — an unlocked spec is still being edited, so it's shown greyed + clearly
  // marked "Not locked" and can't be picked.
  const SelectRow = ({ s }: { s: SpecRow }) => {
    const cfg = rcfg(s.readiness);
    if (!s.is_locked) {
      return (
        <div className="w-full flex items-center gap-2 px-3 py-2 opacity-55 cursor-not-allowed"
             title="Not locked — lock (finalize) this spec before adding it to a release">
          <span className="h-4 w-4 shrink-0" />
          <FileText className="h-4 w-4 text-muted-foreground shrink-0" />
          <span className="flex-1 text-sm truncate text-muted-foreground">{s.title}</span>
          <Badge variant="outline" className="text-[10px] shrink-0 gap-1 text-muted-foreground border-muted-foreground/40">
            <Unlock className="h-3 w-3" /> Not locked
          </Badge>
        </div>
      );
    }
    const on = selectedIds.has(s.id);
    return (
      <button type="button" onClick={() => toggle(s.id)}
              className={`w-full flex items-center gap-2 px-3 py-2 text-left transition-colors ${on ? 'bg-primary/5' : 'hover:bg-muted/60'}`}>
        <span className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border ${on ? 'bg-primary border-primary text-primary-foreground' : 'border-muted-foreground/40'}`}>
          {on && <Check className="h-3 w-3" />}
        </span>
        <Lock className="h-3.5 w-3.5 text-emerald-500 shrink-0" />
        <span className="flex-1 text-sm truncate">{s.title}</span>
        <Badge variant="outline" className="text-[10px] shrink-0" style={{ borderColor: cfg.color, color: cfg.color }}>{cfg.label}</Badge>
      </button>
    );
  };

  return (
    <div className="space-y-6">
      {/* Toolbar: New release from specs */}
      <div className="flex items-center justify-between gap-2">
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
        {selectMode ? (
          <div className="flex items-center gap-2 shrink-0">
            <Button size="sm" disabled={selectedIds.size === 0 || creating} onClick={createReleaseFromSpecs}>
              {creating ? <Loader2 className="h-4 w-4 mr-1.5 animate-spin" /> : <Rocket className="h-4 w-4 mr-1.5" />}
              New release from specs{selectedIds.size > 0 ? ` (${selectedIds.size})` : ''}
            </Button>
            <Button variant="ghost" size="sm" onClick={exitSelect}><X className="h-4 w-4" /></Button>
          </div>
        ) : (
          <Button variant="outline" size="sm" className="shrink-0" onClick={() => setSelectMode(true)}>
            <Rocket className="h-4 w-4 mr-1.5" /> New release from specs
          </Button>
        )}
      </div>

      {/* Select mode: locked (finalized) specs are pickable; unlocked ones show greyed. */}
      {selectMode && (
        <div>
          <h2 className="text-sm font-semibold mb-1">Select specs to include</h2>
          <p className="text-xs text-muted-foreground mb-2">
            Only <span className="inline-flex items-center gap-0.5"><Lock className="h-3 w-3 text-emerald-500" />locked</span> (finalized) specs can be added — unlocked specs are shown greyed until you lock them.
          </p>
          <Card>
            <CardContent className="p-0 divide-y divide-border max-h-[60vh] overflow-y-auto">
              {[...rows].sort((a, b) => Number(b.is_locked) - Number(a.is_locked)).map((s) => <SelectRow key={s.id} s={s} />)}
            </CardContent>
          </Card>
        </div>
      )}

      <div className={`grid gap-4 lg:grid-cols-2 ${selectMode ? 'hidden' : ''}`}>
        {/* Needs attention */}
        <div>
          <h2 className="text-sm font-semibold mb-2 flex items-center gap-1.5">
            <AlertTriangle className="h-4 w-4 text-amber-500" /> Needs attention
          </h2>
          <Card>
            <CardContent className="p-0 divide-y divide-border">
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
            <CardContent className="p-0 divide-y divide-border">
              {recent.map((s) => <Row key={s.id} s={s} />)}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
