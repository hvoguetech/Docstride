'use client';

/**
 * BuilderChanges (SpecOps, atlas #608) — the "Changes" tab for the active spec. Capture a change
 * signal, and the server runs Impact Analysis (which ACs/sections it affects, with severity +
 * rationale). The PM reviews an impact graph instead of rereading the PRD. P2 (#609) will turn an
 * impact report into a proposed spec revision.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Loader2, Zap, Plus, X } from 'lucide-react';

interface ImpactItem { target_type: string; target_id: string; target_ref: string; severity: string; rationale: string }
interface Impact { affected: ImpactItem[]; summary?: string | null; analyzed?: boolean }
interface Change {
  id: string; ref?: string | null; title?: string | null; source?: string | null;
  status: string; impact?: Impact | null; created_at?: string | null;
}

const SEV_CLS: Record<string, string> = {
  high: 'bg-red-100 text-red-800 dark:bg-red-950/50 dark:text-red-200',
  medium: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200',
  low: 'bg-muted text-muted-foreground',
};

export function BuilderChanges({ slug, docId }: { slug: string; docId: string }) {
  const [changes, setChanges] = useState<Change[]>([]);
  const [loading, setLoading] = useState(true);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState('');
  const [source, setSource] = useState('');
  const [material, setMaterial] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [reanalyzing, setReanalyzing] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!slug || !docId) return;
    setLoading(true);
    try {
      const r = await apiFetch<{ change_events: Change[] }>(`/workspaces/${slug}/documents/${docId}/change-events`);
      setChanges(r.change_events ?? []);
    } catch { setChanges([]); } finally { setLoading(false); }
  }, [slug, docId]);
  useEffect(() => { load(); }, [load]);

  const submit = async () => {
    if (!material.trim()) { setError('Paste the change signal (what happened)'); return; }
    setBusy(true); setError(null);
    try {
      await apiFetch(`/workspaces/${slug}/documents/${docId}/change-events`, {
        method: 'POST',
        body: JSON.stringify({ title: title || undefined, source: source || undefined, source_material: material }),
      });
      setTitle(''); setSource(''); setMaterial(''); setAdding(false);
      await load();
    } catch (e: any) {
      setError(e?.message || 'Failed to capture the change');
    } finally { setBusy(false); }
  };

  const reanalyze = async (id: string) => {
    setReanalyzing(id);
    try { await apiFetch(`/change-events/${id}/analyze`, { method: 'POST', body: '{}' }); await load(); }
    catch { /* ignore */ } finally { setReanalyzing(null); }
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold"><Zap className="h-4 w-4" /> Change events</h2>
          <p className="text-xs text-muted-foreground">Capture what changed; see which requirements it affects — no PRD reread.</p>
        </div>
        {!adding && (
          <Button size="sm" onClick={() => { setAdding(true); setError(null); }}>
            <Plus className="mr-1 h-4 w-4" /> Add change
          </Button>
        )}
      </div>

      {adding && (
        <div className="space-y-2 rounded-md border p-3">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium">New change</span>
            <button onClick={() => setAdding(false)} aria-label="Cancel"><X className="h-4 w-4 text-muted-foreground" /></button>
          </div>
          <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Title (optional)"
            className="w-full rounded-md border bg-background px-2 py-1.5 text-sm" />
          <input value={source} onChange={(e) => setSource(e.target.value)} placeholder="Source (e.g. Stripe announcement, Slack #eng)"
            className="w-full rounded-md border bg-background px-2 py-1.5 text-sm" />
          <textarea value={material} onChange={(e) => setMaterial(e.target.value)} rows={4}
            placeholder="Paste what happened — the customer request, API change, engineering constraint, competitor move…"
            className="w-full rounded-md border bg-background px-2 py-1.5 text-sm" />
          {error && <p className="text-sm text-destructive">{error}</p>}
          <div className="flex items-center gap-2">
            <Button size="sm" onClick={submit} disabled={busy}>
              {busy ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Zap className="mr-1 h-4 w-4" />}
              Capture + analyze impact
            </Button>
            <span className="text-xs text-muted-foreground">Analysis runs on save (a few seconds).</span>
          </div>
        </div>
      )}

      {loading ? (
        <div className="flex justify-center py-10"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
      ) : changes.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">No change events yet. Capture the first signal that could affect this spec.</p>
      ) : (
        <div className="space-y-3">
          {changes.map((c) => (
            <div key={c.id} className="rounded-md border p-3">
              <div className="flex items-center gap-2">
                {c.ref && <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">{c.ref}</span>}
                <span className="truncate text-sm font-medium">{c.title || 'Change'}</span>
                {c.source && <span className="truncate text-xs text-muted-foreground">· {c.source}</span>}
                <button onClick={() => reanalyze(c.id)} className="ml-auto text-xs text-muted-foreground hover:text-foreground" title="Re-run impact">
                  {reanalyzing === c.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Re-analyze'}
                </button>
              </div>
              {c.impact?.summary && <p className="mt-1 text-sm">{c.impact.summary}</p>}
              {c.impact?.affected && c.impact.affected.length > 0 ? (
                <ul className="mt-2 space-y-1">
                  {c.impact.affected.map((a, i) => (
                    <li key={i} className="flex items-start gap-2 text-sm">
                      <span className={`mt-0.5 rounded px-1.5 py-0.5 text-[10px] font-medium uppercase ${SEV_CLS[a.severity] || SEV_CLS.low}`}>{a.severity}</span>
                      <span className="font-medium">{a.target_ref || a.target_type}</span>
                      <span className="text-muted-foreground">— {a.rationale}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1 text-xs text-muted-foreground">
                  {c.status === 'analyzed' ? 'No spec objects affected.' : 'Not analyzed yet.'}
                </p>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
