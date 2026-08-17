'use client';

// Document version history for the Builder (atlas #447 follow-up): list revisions, view a revision,
// diff it against ANY other version (base selector, defaults to current), and revert. Viewing/diffing
// is read-only; revert is the one mutating action and is gated behind an inline confirm.

import { useEffect, useRef, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Loader2, RotateCcw, MessageSquare } from 'lucide-react';
import { cn } from '@/lib/utils';
import { toast } from 'sonner';

interface ApiRevision {
  id: string;
  revision_number: number;
  editor_id: string;
  title?: string;
  summary?: string;
  content_text?: string;
  content?: string;
  created_at: string;
  is_live?: boolean;    // the live/current (active) version
  is_draft?: boolean;   // the open working draft (staged, not yet published)
}
interface ApiDoc { id: string; current_revision?: ApiRevision | null; revisions?: ApiRevision[] }

// Minimal LCS line diff → rows tagged same / add / del (old = base, new = viewed revision).
type DiffRow = { t: 'same' | 'add' | 'del'; text: string };
function lineDiff(oldText: string, newText: string): DiffRow[] {
  const a = oldText.split('\n');
  const b = newText.split('\n');
  const n = a.length, m = b.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const rows: DiffRow[] = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { rows.push({ t: 'same', text: a[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { rows.push({ t: 'del', text: a[i] }); i++; }
    else { rows.push({ t: 'add', text: b[j] }); j++; }
  }
  while (i < n) rows.push({ t: 'del', text: a[i++] });
  while (j < m) rows.push({ t: 'add', text: b[j++] });
  return rows;
}

export function SpecHistory({ owner, repo, docId, slug, onEditInChat }: { owner?: string; repo?: string; docId: string; slug?: string; onEditInChat?: () => void }) {
  const qc = useQueryClient();
  // Scope-agnostic: a repo-bound spec uses /repos/{owner}/{repo}/…, a repo-less workspace spec uses
  // /workspaces/{slug}/… (same revision list / view / diff / revert contract) — atlas.
  const wsMode = Boolean(slug) && (!owner || !repo);
  const base = wsMode ? `/workspaces/${slug}/documents/${docId}` : `/repos/${owner}/${repo}/documents/${docId}`;
  const detailKey = wsMode ? ['builder', 'ws-doc-detail', slug, docId] : queryKeys.docs.detail(owner!, repo!, docId);
  const { data: doc } = useApiQuery<ApiDoc>(detailKey, base);
  const revisions = doc?.revisions ?? [];
  const currentNum = doc?.current_revision?.revision_number ?? 0;
  const currentText = doc?.current_revision?.content_text || doc?.current_revision?.content || '';

  const cache = useRef<Map<string, string>>(new Map());
  const [viewing, setViewing] = useState<ApiRevision | null>(null);
  const [baseId, setBaseId] = useState<string>('current'); // 'current' or a revision id — the diff base
  const [diff, setDiff] = useState(false);
  const [viewText, setViewText] = useState<string | null>(null);
  const [baseText, setBaseText] = useState<string>('');
  const [loading, setLoading] = useState(false);
  const [reverting, setReverting] = useState(false);
  const [confirmRevert, setConfirmRevert] = useState(false);

  // Fetch (and cache) a revision's full text; current revision's text is already in hand.
  const getContent = async (rev: ApiRevision): Promise<string> => {
    if (rev.revision_number === currentNum) return currentText;
    const hit = cache.current.get(rev.id);
    if (hit != null) return hit;
    const r = await apiFetch<ApiRevision>(`${base}/revisions/${rev.id}`);
    const t = r.content_text || r.content || '';
    cache.current.set(rev.id, t);
    return t;
  };

  // Load the viewed revision's text.
  useEffect(() => {
    if (!viewing) { setViewText(null); return; }
    let cancelled = false;
    setLoading(true);
    getContent(viewing).then((t) => { if (!cancelled) setViewText(t); }).catch(() => { if (!cancelled) setViewText(''); }).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [viewing?.id]);

  // Load the comparison base's text.
  useEffect(() => {
    if (baseId === 'current') { setBaseText(currentText); return; }
    const rev = revisions.find((r) => r.id === baseId);
    if (!rev) { setBaseText(''); return; }
    let cancelled = false;
    getContent(rev).then((t) => { if (!cancelled) setBaseText(t); }).catch(() => { if (!cancelled) setBaseText(''); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseId, currentText]);

  const openRevision = (rev: ApiRevision) => { setViewing(rev); setBaseId('current'); setDiff(false); setConfirmRevert(false); };

  const revert = async (rev: ApiRevision) => {
    setReverting(true);
    try {
      await apiFetch(`${base}/revert`, { method: 'POST', body: JSON.stringify({ revision_number: rev.revision_number }) });
      qc.invalidateQueries({ queryKey: detailKey });
      toast.success(`Reverted to v${rev.revision_number}`);
      setConfirmRevert(false); setViewing(null);
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Revert failed'); } finally { setReverting(false); }
  };

  // One-click "edit this version in chat": bring the chosen version's content to the head (revert —
  // unless it's already the live/draft head), then hand off to the chat composer (onEditInChat). The
  // chat edits the head, so after this the next message refines exactly this version (atlas).
  const editInChat = async (rev: ApiRevision) => {
    const needsRevert = !rev.is_live && !rev.is_draft && rev.revision_number !== currentNum;
    setReverting(true);
    try {
      if (needsRevert) {
        await apiFetch(`${base}/revert`, { method: 'POST', body: JSON.stringify({ revision_number: rev.revision_number }) });
        qc.invalidateQueries({ queryKey: detailKey });
        toast.success(`Reverted to v${rev.revision_number} — now ask the chat to change it`);
      } else {
        toast.message('Ask the chat to change this spec');
      }
      setConfirmRevert(false); setViewing(null);
      onEditInChat?.();
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Could not start editing'); } finally { setReverting(false); }
  };

  if (!revisions.length) {
    return <div className="rounded-md border p-2 text-xs text-muted-foreground">No revisions yet.</div>;
  }

  return (
    <div className="max-h-80 space-y-2 overflow-y-auto rounded-md border p-2 text-sm">
      {viewing ? (
        <div>
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => setViewing(null)}>← Back</Button>
            <span className="text-xs text-muted-foreground">v{viewing.revision_number} · {viewing.editor_id}</span>
            <Button variant={diff ? 'secondary' : 'ghost'} size="sm" onClick={() => setDiff((d) => !d)}>
              {diff ? 'Rendered' : 'Diff'}
            </Button>
            {diff && (
              <label className="flex items-center gap-1 text-xs text-muted-foreground">
                vs
                <select
                  value={baseId}
                  onChange={(e) => setBaseId(e.target.value)}
                  className="h-7 rounded-md border bg-background px-1.5 text-xs"
                >
                  <option value="current">current (v{currentNum})</option>
                  {revisions.filter((r) => r.id !== viewing.id).map((r) => (
                    <option key={r.id} value={r.id}>v{r.revision_number}</option>
                  ))}
                </select>
              </label>
            )}
            {onEditInChat && (
              <Button variant="secondary" size="sm" className="ml-auto" disabled={reverting}
                onClick={() => editInChat(viewing)}>
                <MessageSquare className="mr-1.5 h-3.5 w-3.5" /> Edit in chat
              </Button>
            )}
            {!viewing.is_live && !viewing.is_draft && viewing.revision_number !== currentNum && (
              <Button variant="outline" size="sm" className={onEditInChat ? '' : 'ml-auto'}
                onClick={() => setConfirmRevert(true)}>
                <RotateCcw className="mr-1.5 h-3.5 w-3.5" /> Revert
              </Button>
            )}
          </div>
          {confirmRevert && (
            <div className="mb-2 rounded-md border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950/40">
              Revert the document to v{viewing.revision_number}? This writes a new revision with that content.
              <div className="mt-1.5 flex justify-end gap-2">
                <Button variant="ghost" size="sm" onClick={() => setConfirmRevert(false)}>Cancel</Button>
                <Button size="sm" onClick={() => revert(viewing)} disabled={reverting}>
                  {reverting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Revert'}
                </Button>
              </div>
            </div>
          )}
          {loading ? (
            <div className="flex justify-center py-4"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
          ) : diff ? (
            <>
              <div className="mb-1 text-[11px] text-muted-foreground">
                {baseId === 'current' ? `v${currentNum} (current)` : `v${revisions.find((r) => r.id === baseId)?.revision_number ?? '?'}`} → v{viewing.revision_number}
              </div>
              <pre className="whitespace-pre-wrap font-mono text-xs leading-relaxed">
                {lineDiff(baseText, viewText || '').map((row, i) => (
                  <div key={i} className={cn(
                    row.t === 'add' && 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
                    row.t === 'del' && 'bg-red-500/10 text-red-700 line-through dark:text-red-400',
                  )}>
                    {row.t === 'add' ? '+ ' : row.t === 'del' ? '- ' : '  '}{row.text || ' '}
                  </div>
                ))}
              </pre>
            </>
          ) : (
            <pre className="whitespace-pre-wrap font-mono text-xs leading-relaxed">{viewText || ' '}</pre>
          )}
        </div>
      ) : (
        <div className="space-y-1">
          {revisions.map((rev) => (
            <div key={rev.id} className="group flex items-start gap-2 rounded p-1.5 hover:bg-accent">
              <button
                type="button"
                onClick={() => openRevision(rev)}
                className="flex min-w-0 flex-1 items-start gap-2 text-left"
              >
                <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-muted text-[10px] font-mono font-bold">{rev.revision_number}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate">
                    {rev.summary || 'No summary'}
                    {rev.is_live ? (
                      <span className="ml-1.5 rounded bg-emerald-100 px-1 py-0.5 text-[9px] font-medium uppercase text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">live</span>
                    ) : rev.is_draft ? (
                      <span className="ml-1.5 rounded bg-amber-100 px-1 py-0.5 text-[9px] font-medium uppercase text-amber-800 dark:bg-amber-950/50 dark:text-amber-200">draft</span>
                    ) : null}
                  </span>
                  <span className="block text-[11px] text-muted-foreground">{rev.editor_id}</span>
                </span>
              </button>
              {/* One-click "edit this version in chat": revert to it (if it's an older version) then
                  hand off to the composer. Shown on row hover; the live/draft head needs no revert. */}
              {onEditInChat && (
                <button
                  type="button"
                  onClick={() => editInChat(rev)}
                  disabled={reverting}
                  title="Bring this version to the top and edit it in chat"
                  className="shrink-0 self-center inline-flex items-center gap-1 rounded px-1.5 py-1 text-[11px] text-primary opacity-0 transition hover:bg-primary/10 focus:opacity-100 group-hover:opacity-100"
                >
                  <MessageSquare className="h-3 w-3" /> Edit in chat
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
