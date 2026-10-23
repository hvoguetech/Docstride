'use client';

/**
 * Docs landing overview — replaces the old main list (which duplicated the explorer tree).
 * Surfaces the governed signals we already compute (specs-overview): specs that need attention
 * (draft/in_review, low quality, incomplete ACs) and a readiness breakdown. Browsing — including
 * sorting by recently updated — lives in the left tree; this side is for insight + jumping in.
 */

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useApiQuery } from '@/lib/api-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Loader2, FileText, Lock, Unlock, AlertTriangle, Rocket, Check, X, Shapes, ArrowUpDown } from 'lucide-react';

export interface SpecRow {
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

// Sort for the Needs attention list (the icon beside "New release from specs"). Remembered per browser.
type AttentionSort = 'updated' | 'updated-asc' | 'name' | 'name-desc';
const SORT_LABELS: Record<AttentionSort, string> = {
  updated: 'Recently updated',
  'updated-asc': 'Least recently updated',
  name: 'Name (A–Z)',
  'name-desc': 'Name (Z–A)',
};
const SORT_KEY = 'docs-attention-sort';
const ts = (s: SpecRow) => Date.parse(s.updated_at || '') || 0;
const SORTERS: Record<AttentionSort, (a: SpecRow, b: SpecRow) => number> = {
  updated: (a, b) => ts(b) - ts(a),
  'updated-asc': (a, b) => ts(a) - ts(b),
  name: (a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: 'base', numeric: true }),
  'name-desc': (a, b) => b.title.localeCompare(a.title, undefined, { sensitivity: 'base', numeric: true }),
};

function needsAttention(s: SpecRow): string | null {
  if (['draft', 'in_review', 'needs_rework'].includes(s.readiness)) return rcfg(s.readiness).label;
  if (s.quality_aggregate != null && s.quality_aggregate < 50) return `Low quality (${s.quality_aggregate})`;
  if (s.ac_total > 0 && s.ac_met < s.ac_total) return `ACs ${s.ac_met}/${s.ac_total}`;
  return null;
}

// `diagramCount`: diagrams, data models, mockups and drawings in the project. The specs-overview
// endpoint only covers specs, so the page passes this in to show it beside the readiness counts
// (and make Total match the Specs tab).
// `docTypes`: document id → its document type (category name, e.g. "gstack Plan"), from the page's
// documents list — specs-overview doesn't carry it. Shown in Needs attention instead of repeating
// the status.
export function DocsOverview({
  owner,
  repo,
  diagramCount = 0,
  docTypes = {},
  onOpenDoc,
  rows: rowsProp,
  releaseEnabled = true,
}: {
  owner: string;
  repo: string;
  diagramCount?: number;
  docTypes?: Record<string, string | null | undefined>;
  // When set, clicking a spec shows it in place (the Specs page) instead of navigating to its page.
  onOpenDoc?: (id: string) => void;
  // Rows supplied by the caller instead of the project's specs-overview (the workspace Documents
  // page, which has no single project). The project fetch is skipped when set.
  rows?: SpecRow[];
  // Hide "New release from specs" (releases belong to a project).
  releaseEnabled?: boolean;
}) {
  const router = useRouter();
  const { data: fetched, isLoading: fetching } = useApiQuery<SpecRow[]>(
    ['specs-overview', owner, repo], rowsProp ? null : `/repos/${owner}/${repo}/documents/specs-overview`);
  const data = rowsProp ?? fetched;
  const isLoading = rowsProp ? false : fetching;

  // Multi-select → "New release from specs".
  const [selectMode, setSelectMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [creating, setCreating] = useState(false);
  const [sort, setSort] = useState<AttentionSort>('updated');
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(SORT_KEY) as AttentionSort | null;
      if (saved && saved in SORT_LABELS) setSort(saved);
    } catch { /* ignore */ }
  }, []);
  const changeSort = (next: AttentionSort) => {
    setSort(next);
    try { window.localStorage.setItem(SORT_KEY, next); } catch { /* ignore */ }
  };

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

  const attention = [...rows].sort(SORTERS[sort]).map((s) => ({ s, why: needsAttention(s) })).filter((x) => x.why).slice(0, 8);

  // Readiness breakdown.
  const counts: Record<string, number> = {};
  for (const s of rows) counts[s.readiness] = (counts[s.readiness] || 0) + 1;
  const order = ['draft', 'in_review', 'needs_rework', 'agent_ready', 'in_progress', 'done'];

  const docHref = (id: string) => `/${owner}/${repo}/docs/${id}`;

  const Row = ({ s, badge }: { s: SpecRow; badge?: React.ReactNode }) => {
    const cfg = rcfg(s.readiness);
    const content = (
      <>
        <FileText className="h-4 w-4 text-primary shrink-0" />
        {s.is_locked && <Lock className="h-3 w-3 text-amber-500 shrink-0" />}
        <span className="flex-1 text-sm truncate">{s.title}</span>
        {badge}
        <Badge variant="outline" className="text-[10px] shrink-0" style={{ borderColor: cfg.color, color: cfg.color }}>{cfg.label}</Badge>
        {s.quality_aggregate != null && (
          <Badge variant="outline" className="text-[10px] shrink-0" style={{ borderColor: qColor(s.quality_aggregate), color: qColor(s.quality_aggregate) }}>{s.quality_aggregate}</Badge>
        )}
      </>
    );
    return onOpenDoc ? (
      <button type="button" onClick={() => onOpenDoc(s.id)} className="w-full text-left flex items-center gap-2 px-3 py-2 hover:bg-muted/50 transition-colors">
        {content}
      </button>
    ) : (
      <Link href={docHref(s.id)} className="flex items-center gap-2 px-3 py-2 hover:bg-muted/50 transition-colors">
        {content}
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
              className={`w-full flex items-center gap-2 px-3 py-2 text-left transition-colors ${on ? 'bg-primary/5' : 'hover:bg-muted/50'}`}>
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
          {diagramCount > 0 && (
            <div className="flex items-center gap-1.5 rounded-md border px-2.5 py-1.5" title="Diagrams, data models, mockups and drawings">
              <Shapes className="h-3.5 w-3.5 text-muted-foreground" />
              <span className="text-xs text-muted-foreground">Diagrams &amp; models</span>
              <span className="text-sm font-semibold">{diagramCount}</span>
            </div>
          )}
          <div className="flex items-center gap-1.5 rounded-md border px-2.5 py-1.5">
            <span className="text-xs text-muted-foreground">Total</span>
            <span className="text-sm font-semibold">{rows.length + diagramCount}</span>
          </div>
        </div>
        {selectMode ? (
          <div className="flex items-center gap-2 shrink-0">
            <Button size="sm" disabled={selectedIds.size === 0 || creating} onClick={createReleaseFromSpecs}>
              {creating ? <Loader2 className="h-4 w-4 mr-1.5 animate-spin" /> : <Rocket className="h-4 w-4 mr-1.5" />}
              New release from specs{selectedIds.size > 0 ? ` (${selectedIds.size})` : ''}
            </Button>
            <IconTooltip label="Cancel selection">
              <Button variant="ghost" size="sm" onClick={exitSelect} aria-label="Cancel selection"><X className="h-4 w-4" /></Button>
            </IconTooltip>
          </div>
        ) : (
          <div className="flex shrink-0 items-center gap-2">
            <DropdownMenu>
              <IconTooltip label={`Sort: ${SORT_LABELS[sort]}`}>
                <DropdownMenuTrigger asChild>
                  <Button
                    variant="outline"
                    size="sm"
                    className={`h-9 w-9 p-0 ${sort === 'updated' ? '' : 'text-primary'}`}
                    aria-label={`Sort specs (now: ${SORT_LABELS[sort]})`}
                  >
                    <ArrowUpDown className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
              </IconTooltip>
              <DropdownMenuContent align="end" className="w-52" onCloseAutoFocus={(e) => e.preventDefault()}>
                <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">Sort by</DropdownMenuLabel>
                {(Object.keys(SORT_LABELS) as AttentionSort[]).map((k) => (
                  <DropdownMenuItem key={k} onClick={() => changeSort(k)} className="justify-between gap-2">
                    {SORT_LABELS[k]}
                    {sort === k && <Check className="h-4 w-4 shrink-0" />}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
            {releaseEnabled && (
              <IconTooltip label="New release from specs">
                <Button variant="outline" size="sm" className="h-9 w-9 p-0" onClick={() => setSelectMode(true)}
                        aria-label="New release from specs">
                  <Rocket className="h-4 w-4" />
                </Button>
              </IconTooltip>
            )}
          </div>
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
            <CardContent className="p-0 divide-y max-h-[60vh] overflow-y-auto">
              {[...rows].sort((a, b) => Number(b.is_locked) - Number(a.is_locked)).map((s) => <SelectRow key={s.id} s={s} />)}
            </CardContent>
          </Card>
        </div>
      )}

      <div className={`grid gap-4 ${selectMode ? 'hidden' : ''}`}>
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
                <Row
                  key={s.id}
                  s={s}
                  badge={
                    <>
                      {/* A non-status reason (low quality, open ACs) is still worth showing; a status
                          reason would just repeat the status badge, so show the document type instead. */}
                      {why && why !== rcfg(s.readiness).label && (
                        <span className="text-xs text-amber-600 shrink-0">{why}</span>
                      )}
                      <span className="text-xs text-muted-foreground shrink-0">{docTypes[s.id] || 'No type'}</span>
                    </>
                  }
                />
              ))}
            </CardContent>
          </Card>
        </div>

      </div>
    </div>
  );
}
