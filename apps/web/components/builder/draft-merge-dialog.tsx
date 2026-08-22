'use client';

/**
 * DraftMergeDialog — section-level "pick and choose" merge of a spec's open draft (atlas).
 *
 * Instead of one all-or-nothing Publish, this shows every CHANGED section (added / removed / modified)
 * with its diff and an Accept toggle. "Merge" POSTs the accepted section keys to
 * /workspaces/{slug}/documents/{docId}/publish-sections — accepted sections go live, rejected ones keep
 * the current version, and the draft is consumed. Reused by the chat draft card and the Spec tab.
 */

import { useEffect, useMemo, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Textarea } from '@/components/ui/textarea';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Loader2, GitMerge, Trash2, Plus, Minus, PencilLine } from 'lucide-react';

type Status = 'added' | 'removed' | 'modified' | 'unchanged';
type Section = { key: string; heading: string; level: number; status: Status; live: string | null; draft: string | null };

// Minimal LCS line diff (mirrors the app's existing spec diffs) for a modified section.
function lineDiff(a: string, b: string): { t: 'ctx' | 'add' | 'del'; text: string }[] {
  const A = a.split('\n'), B = b.split('\n');
  const n = A.length, m = B.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--)
      dp[i][j] = A[i] === B[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out: { t: 'ctx' | 'add' | 'del'; text: string }[] = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (A[i] === B[j]) { out.push({ t: 'ctx', text: A[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { out.push({ t: 'del', text: A[i] }); i++; }
    else { out.push({ t: 'add', text: B[j] }); j++; }
  }
  while (i < n) out.push({ t: 'del', text: A[i++] });
  while (j < m) out.push({ t: 'add', text: B[j++] });
  return out;
}

const STATUS_META: Record<Exclude<Status, 'unchanged'>, { label: string; accept: string; badge: string; Icon: typeof Plus }> = {
  added: { label: 'New section', accept: 'Add it', badge: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300', Icon: Plus },
  removed: { label: 'Removed', accept: 'Remove it', badge: 'bg-red-100 text-red-700 dark:bg-red-950/50 dark:text-red-300', Icon: Minus },
  modified: { label: 'Edited', accept: 'Take the edit', badge: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200', Icon: PencilLine },
};

function DiffBody({ s }: { s: Section }) {
  let rows: { t: 'ctx' | 'add' | 'del'; text: string }[];
  if (s.status === 'added') rows = (s.draft || '').split('\n').map((text) => ({ t: 'add', text }));
  else if (s.status === 'removed') rows = (s.live || '').split('\n').map((text) => ({ t: 'del', text }));
  else rows = lineDiff(s.live || '', s.draft || '');
  return (
    <pre className="mt-1 max-h-48 overflow-auto rounded-md border bg-muted/40 p-2 text-[11px] leading-relaxed">
      {rows.map((r, i) => (
        <div key={i} className={
          r.t === 'add' ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
            : r.t === 'del' ? 'bg-red-500/10 text-red-700 line-through/0 dark:text-red-300'
              : 'text-muted-foreground'}>
          <span className="select-none opacity-60">{r.t === 'add' ? '+ ' : r.t === 'del' ? '- ' : '  '}</span>
          {r.text || ' '}
        </div>
      ))}
    </pre>
  );
}

export function DraftMergeDialog({
  workspaceSlug, docId, onClose, onMerged,
}: {
  workspaceSlug: string;
  docId: string;
  onClose: () => void;
  onMerged?: () => void;
}) {
  const [sections, setSections] = useState<Section[] | null>(null);
  const [accepted, setAccepted] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<'' | 'merge' | 'discard'>('');
  // Human rationale for this merge — the "why" — saved as the new revision's summary (Version history)
  // instead of the auto "Merged N section(s)". Optional; blank keeps the auto summary.
  const [rationale, setRationale] = useState('');

  useEffect(() => {
    let cancelled = false;
    apiFetch<{ has_draft: boolean; sections: Section[] }>(
      `/workspaces/${workspaceSlug}/documents/${docId}/draft/section-diff`)
      .then((r) => {
        if (cancelled) return;
        const secs = r.sections || [];
        setSections(secs);
        // Default: every change pre-accepted (review-and-opt-out), so "Merge" ≈ full publish.
        setAccepted(new Set(secs.filter((s) => s.status !== 'unchanged').map((s) => s.key)));
      })
      .catch(() => { if (!cancelled) setSections([]); });
    return () => { cancelled = true; };
  }, [workspaceSlug, docId]);

  const changed = useMemo(() => (sections || []).filter((s) => s.status !== 'unchanged'), [sections]);
  const toggle = (key: string) => setAccepted((prev) => {
    const next = new Set(prev);
    next.has(key) ? next.delete(key) : next.add(key);
    return next;
  });

  const merge = async () => {
    setBusy('merge');
    try {
      await apiFetch(`/workspaces/${workspaceSlug}/documents/${docId}/publish-sections`,
        { method: 'POST', body: JSON.stringify({ accepted: [...accepted], summary: rationale.trim() || undefined }) });
      const n = accepted.size;
      toast.success(n === changed.length ? 'Merged the draft' : `Merged ${n} of ${changed.length} changes`);
      onMerged?.();
      onClose();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not merge the draft');
    } finally { setBusy(''); }
  };

  const discard = async () => {
    setBusy('discard');
    try {
      await apiFetch(`/workspaces/${workspaceSlug}/documents/${docId}/draft`, { method: 'DELETE' });
      toast.success('Discarded the draft');
      onMerged?.();
      onClose();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not discard the draft');
    } finally { setBusy(''); }
  };

  const loading = sections === null;

  return (
    <Dialog open onOpenChange={(o) => { if (!o && !busy) onClose(); }}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><GitMerge className="h-4 w-4" /> Review &amp; merge draft</DialogTitle>
          <DialogDescription>
            Pick which section changes go into the live spec. Unchecked changes keep the current version.
          </DialogDescription>
        </DialogHeader>

        <ScrollArea className="max-h-[55vh] rounded-md border">
          <div className="space-y-3 p-2">
            {loading ? (
              <div className="flex justify-center py-10"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
            ) : changed.length === 0 ? (
              <p className="py-10 text-center text-sm text-muted-foreground">No changes in this draft.</p>
            ) : changed.map((s) => {
              const meta = STATUS_META[s.status as Exclude<Status, 'unchanged'>];
              return (
                <div key={s.key} className="rounded-lg border p-2.5">
                  <label className="flex cursor-pointer items-center gap-2">
                    <Checkbox checked={accepted.has(s.key)} onCheckedChange={() => toggle(s.key)} />
                    <meta.Icon className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    <span className="truncate text-sm font-medium">{s.heading || '(intro)'}</span>
                    <span className={`ml-1 shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium ${meta.badge}`}>{meta.label}</span>
                    <span className="ml-auto shrink-0 text-[11px] text-muted-foreground">
                      {accepted.has(s.key) ? meta.accept : 'Keep current'}
                    </span>
                  </label>
                  <DiffBody s={s} />
                </div>
              );
            })}
          </div>
        </ScrollArea>

        {!loading && changed.length > 0 && (
          <div className="space-y-1">
            <label className="text-xs font-medium text-muted-foreground">Why this change? (optional)</label>
            <Textarea
              value={rationale}
              onChange={(e) => setRationale(e.target.value)}
              maxLength={500}
              rows={2}
              placeholder="e.g. Deferred billing to Q4, cut scope for the pilot — saved as this version's summary."
              className="resize-none text-sm"
              disabled={!!busy}
            />
          </div>
        )}

        <DialogFooter className="items-center gap-2 sm:justify-between">
          <Button variant="ghost" size="sm" className="gap-1.5 text-destructive hover:text-destructive"
            onClick={discard} disabled={!!busy}>
            {busy === 'discard' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Trash2 className="h-4 w-4" />} Discard draft
          </Button>
          <div className="flex items-center gap-2">
            <span className="text-xs text-muted-foreground">{accepted.size} of {changed.length} selected</span>
            <Button variant="ghost" onClick={onClose} disabled={!!busy}>Cancel</Button>
            <Button onClick={merge} disabled={!!busy || loading} className="gap-1.5">
              {busy === 'merge' ? <Loader2 className="h-4 w-4 animate-spin" /> : <GitMerge className="h-4 w-4" />} Merge
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
