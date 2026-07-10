'use client';

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Loader2, RefreshCw, Sparkles, PencilLine, ListChecks, Link2, Code2 } from 'lucide-react';
import { toast } from 'sonner';

// Unified advisory findings across quality + structure (tech-readiness later). Read-time;
// advisory only. See spec 185f534d. "Re-run analyses" triggers the underlying scorers.
interface FindingAction { text: string; action_type: string }
interface Finding {
  dimension: string;
  check_key: string;
  title: string;
  status: 'ok' | 'weak' | 'gap';
  severity: string;
  evidence?: string | null;
  detail?: Record<string, any> | null;
  action: FindingAction;
}
interface AdvisorSummary {
  overall_status: 'ok' | 'weak' | 'gap';
  total: number;
  by_dimension: Record<string, { ok: number; weak: number; gap: number }>;
}
interface AdvisorReport { document_id: string; findings: Finding[]; summary: AdvisorSummary }

const STATUS_COLOR: Record<string, string> = { ok: '#10B981', weak: '#F59E0B', gap: '#EF4444' };
const STATUS_RANK: Record<string, number> = { gap: 0, weak: 1, ok: 2 };  // worst first
const DIMENSION_ORDER = ['quality', 'structure', 'tech_readiness'];
const DIMENSION_LABEL: Record<string, string> = {
  quality: 'Quality', structure: 'Structure', tech_readiness: 'Tech-readiness',
};
const ACTION_ICON: Record<string, React.ComponentType<{ className?: string }>> = {
  edit_section: PencilLine, add_ac: ListChecks, link_doc: Link2, link_code: Code2,
};

export function SpecAdvisorPanel({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const [report, setReport] = useState<AdvisorReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setReport(await apiFetch<AdvisorReport>(`${base}/advisor`));
    } catch (e) {
      console.error('Failed to load advisor report', e);
    } finally {
      setLoading(false);
    }
  }, [base]);

  useEffect(() => { load(); }, [load]);

  const rerun = async () => {
    setRunning(true);
    try {
      // Fire both underlying analyses (each no-ops without an Anthropic key), then refresh.
      await Promise.allSettled([
        apiFetch(`${base}/quality-score`, { method: 'POST' }),
        apiFetch(`${base}/structure-check`, { method: 'POST' }),
      ]);
      await load();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to re-run analyses');
    } finally {
      setRunning(false);
    }
  };

  const findings = report?.findings ?? [];
  const summary = report?.summary;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
            <Sparkles className="h-4 w-4 text-violet-500" /> Spec Advisor
          </CardTitle>
          <div className="flex items-center gap-1">
            <Button variant="ghost" size="sm" className="h-7 px-2" onClick={load} disabled={loading || running} title="Refresh">
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            </Button>
            <Button variant="outline" size="sm" className="h-7 gap-1 text-xs" onClick={rerun} disabled={running} title="Re-run quality + structure analyses">
              {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />} Re-run
            </Button>
          </div>
        </div>
        {summary && summary.total > 0 && (
          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px]">
            <span
              className="rounded px-1.5 py-0.5 font-semibold uppercase tracking-wide text-white"
              style={{ backgroundColor: STATUS_COLOR[summary.overall_status] }}
            >
              {summary.overall_status}
            </span>
            {DIMENSION_ORDER.filter((d) => summary.by_dimension[d]).map((d) => {
              const c = summary.by_dimension[d];
              return (
                <span key={d} className="text-muted-foreground">
                  {DIMENSION_LABEL[d]} {c.gap}g/{c.weak}w/{c.ok}✓
                </span>
              );
            })}
          </div>
        )}
      </CardHeader>
      <CardContent className="space-y-3">
        {loading && <div className="flex justify-center py-4"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>}

        {!loading && findings.length === 0 && (
          <p className="py-2 text-xs text-muted-foreground">
            No advisory findings yet. Click <span className="font-medium">Re-run</span> to score quality &amp; check structure
            (needs the spec LLM configured).
          </p>
        )}

        {!loading && DIMENSION_ORDER.filter((d) => findings.some((f) => f.dimension === d)).map((dim) => {
          const rows = findings
            .filter((f) => f.dimension === dim)
            .sort((a, b) => STATUS_RANK[a.status] - STATUS_RANK[b.status]);
          return (
            <div key={dim} className="space-y-1.5">
              <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground/70">{DIMENSION_LABEL[dim]}</p>
              {rows.map((f) => {
                const Icon = ACTION_ICON[f.action.action_type];
                return (
                  <div key={f.check_key} className="rounded-md border px-2 py-1.5">
                    <div className="flex items-center gap-2">
                      <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: STATUS_COLOR[f.status] }} title={f.status} />
                      <span className="truncate text-xs font-medium">{f.title}</span>
                    </div>
                    {f.status !== 'ok' && f.action.text && (
                      <div className="mt-1 flex items-start gap-1.5 pl-4 text-[11px] text-muted-foreground">
                        {Icon && <Icon className="mt-0.5 h-3 w-3 shrink-0" />}
                        <span>{f.action.text}</span>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          );
        })}
      </CardContent>
    </Card>
  );
}
