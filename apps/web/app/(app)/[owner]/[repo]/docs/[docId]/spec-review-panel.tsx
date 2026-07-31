'use client';

/**
 * Advisory spec-review panel (atlas #263 §3 — "documents should be compiled").
 *
 * The JUDGMENTAL layer, distinct from the deterministic readiness badge. "Run review" fires the
 * reviewer lenses (requirements / security / architecture / acceptance) in parallel + a conflict
 * pass; findings ADVISE only — they never gate release. A human resolves each (Accept / Dismiss with
 * an optional note); a dismissed finding won't re-surface on the next run.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { ScanSearch, Loader2, Sparkles, Check, X, ChevronRight, ChevronDown, AlertTriangle } from 'lucide-react';
import { toast } from 'sonner';

interface Finding {
  id: string;
  lens: string;
  severity: string;
  title: string;
  detail: string;
  status: string;
  resolution: string | null;
}

const LENS_LABEL: Record<string, string> = {
  conflict: 'Conflicts', security: 'Security', architecture: 'Architecture',
  requirements: 'Requirements', acceptance: 'Acceptance criteria',
};
const LENS_ORDER = ['conflict', 'security', 'architecture', 'requirements', 'acceptance'];

export function SpecReviewPanel({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const [findings, setFindings] = useState<Finding[]>([]);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [noteFor, setNoteFor] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const [showResolved, setShowResolved] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await apiFetch<{ findings: Finding[] }>(`${base}/review`);
      setFindings(r.findings || []);
    } catch { /* none yet */ } finally { setLoading(false); }
  }, [base]);
  useEffect(() => { load(); }, [load]);

  const run = async () => {
    if (running) return;
    setRunning(true);
    try {
      const r = await apiFetch<{ findings: Finding[] }>(`${base}/review`, { method: 'POST' });
      await load();
      if (!(r.findings || []).length) toast.success('Review found no issues.');
    } catch (e: any) {
      toast.error(e?.message || 'Review failed');
    } finally { setRunning(false); }
  };

  const resolve = async (f: Finding, action: 'accept' | 'dismiss') => {
    setSavingId(f.id);
    try {
      const updated = await apiFetch<Finding>(`${base}/review/${f.id}/resolve`, {
        method: 'POST', body: JSON.stringify({ action, note: noteFor === f.id ? note.trim() : '' }),
      });
      setFindings((prev) => prev.map((x) => (x.id === f.id ? updated : x)));
      setNoteFor(null); setNote('');
    } catch (e: any) {
      toast.error(e?.message || 'Failed to record decision');
    } finally { setSavingId(null); }
  };

  const open = findings.filter((f) => f.status === 'open');
  const resolved = findings.filter((f) => f.status !== 'open');
  const groups = LENS_ORDER
    .map((l) => [l, open.filter((f) => f.lens === l)] as const)
    .filter(([, fs]) => fs.length);

  const runBtn = (
    <Button variant="outline" size="sm" className="h-7 gap-1 text-xs" onClick={run} disabled={running}>
      {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
      {running ? 'Reviewing…' : findings.length ? 'Re-run review' : 'Run review'}
    </Button>
  );

  // Nothing yet: a compact call-to-action (self-hides room until asked).
  if (!loading && findings.length === 0) {
    return (
      <Card>
        <CardHeader className="pb-3">
          <div className="flex items-center justify-between">
            <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
              <ScanSearch className="h-4 w-4 text-indigo-500" /> AI review
              <span className="text-xs font-normal text-muted-foreground">advisory · never blocks</span>
            </CardTitle>
            {runBtn}
          </div>
        </CardHeader>
        <CardContent className="pt-0 text-xs text-muted-foreground">
          Reviews the spec across security, architecture, requirements, and acceptance criteria — and
          flags conflicts for you to decide. Findings are suggestions, not gates.
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
            <ScanSearch className="h-4 w-4 text-indigo-500" /> AI review
            <span className="text-xs font-normal text-muted-foreground">
              {open.length ? `${open.length} to review` : 'all resolved'} · advisory
            </span>
          </CardTitle>
          {runBtn}
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {loading && <div className="flex justify-center py-3"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>}
        {running && (
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> Reviewing across security, architecture, requirements, acceptance…
          </div>
        )}

        {groups.map(([lens, fs]) => (
          <div key={lens} className="space-y-1.5">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
              {lens === 'conflict' && <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />}
              {LENS_LABEL[lens] || lens} <span className="font-normal">({fs.length})</span>
            </div>
            {fs.map((f) => (
              <div key={f.id} className={cn('rounded-md border px-2.5 py-2 text-sm',
                lens === 'conflict' ? 'border-amber-300 bg-amber-50/60 dark:border-amber-800 dark:bg-amber-950/30' : '')}>
                <div className="font-medium">{f.title}</div>
                {f.detail && <div className="mt-0.5 whitespace-pre-wrap text-xs text-muted-foreground">{f.detail}</div>}
                {noteFor === f.id && (
                  <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2}
                    placeholder="Optional: record the decision / rationale…" className="mt-1.5 text-xs" />
                )}
                <div className="mt-1.5 flex items-center gap-1">
                  <Button size="sm" variant="ghost" className="h-7 gap-1 text-xs text-emerald-700 dark:text-emerald-300"
                    onClick={() => resolve(f, 'accept')} disabled={savingId === f.id}>
                    {savingId === f.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />} Accept
                  </Button>
                  <Button size="sm" variant="ghost" className="h-7 gap-1 text-xs text-muted-foreground"
                    onClick={() => resolve(f, 'dismiss')} disabled={savingId === f.id}>
                    <X className="h-3.5 w-3.5" /> Dismiss
                  </Button>
                  <Button size="sm" variant="ghost" className="h-7 text-xs text-muted-foreground"
                    onClick={() => { setNoteFor(noteFor === f.id ? null : f.id); setNote(''); }}>
                    {noteFor === f.id ? 'Hide note' : '+ note'}
                  </Button>
                </div>
              </div>
            ))}
          </div>
        ))}

        {!running && open.length === 0 && findings.length > 0 && (
          <div className="text-xs text-muted-foreground">No open findings — all reviewed.</div>
        )}

        {resolved.length > 0 && (
          <div className="space-y-1.5">
            <button type="button" onClick={() => setShowResolved((v) => !v)}
              className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
              {showResolved ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
              {showResolved ? 'Hide' : 'Show'} {resolved.length} resolved
            </button>
            {showResolved && resolved.map((f) => (
              <div key={f.id} className="rounded-md border border-dashed px-2.5 py-1.5 text-xs text-muted-foreground">
                <span className={cn('mr-1.5 rounded px-1 py-0.5 text-[10px] uppercase',
                  f.status === 'accepted' ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300'
                    : 'bg-muted')}>{f.status}</span>
                <span className="font-medium text-foreground/80">{f.title}</span>
                {f.resolution && <div className="mt-0.5 italic">“{f.resolution}”</div>}
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
