'use client';

/**
 * WorkspaceSearchDialog — workspace-wide semantic search over spec content (atlas), master-detail so you
 * can browse results one by one. Posts to /workspaces/{slug}/documents/search (embed → pgvector → rerank
 * → optional grounded answer). The left pane lists hits; selecting one previews the matched section
 * (fetched from the doc) on the right, and "Open spec" navigates only when you choose to leave.
 */

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { renderMarkdown } from '@/lib/render-markdown';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Loader2, Search, FileText, Sparkles, ArrowUpRight } from 'lucide-react';

type Hit = { document_id: string; doc_title: string | null; heading: string | null; snippet: string; score: number };

// Extract the matched section (heading → next same-or-higher heading) from a spec's markdown, mirroring
// the backend's section locator. Falls back to '' when the heading isn't found; null heading = the intro.
function extractSection(md: string, heading: string | null): string {
  if (!md) return '';
  const lines = md.split('\n');
  const isH = (l: string) => /^#{1,6}\s/.test(l);
  if (!heading) {
    const first = lines.findIndex(isH);
    return (first === -1 ? lines : lines.slice(0, first)).join('\n').trim();
  }
  const norm = (s: string) => s.replace(/\s+/g, ' ').trim().toLowerCase();
  const target = norm(heading);
  let start = -1, level = 0;
  for (let i = 0; i < lines.length; i++) {
    const m = lines[i].match(/^(#{1,6})\s+(.+?)\s*#*$/);
    if (m && norm(m[2]) === target) { start = i; level = m[1].length; break; }
  }
  if (start === -1) return '';
  let end = lines.length;
  for (let i = start + 1; i < lines.length; i++) {
    const m = lines[i].match(/^(#{1,6})\s/);
    if (m && m[1].length <= level) { end = i; break; }
  }
  return lines.slice(start, end).join('\n').trim();
}

export function WorkspaceSearchDialog({
  workspaceSlug, onClose, initialQuery,
}: {
  workspaceSlug: string;
  onClose: () => void;
  // Seed the box when opened from a `/search <query>` command — auto-runs that query once on mount.
  // Absent/empty (e.g. the "+"-menu entry) opens an empty, autofocused search.
  initialQuery?: string;
}) {
  const router = useRouter();
  const [q, setQ] = useState('');
  const [busy, setBusy] = useState(false);
  const [hits, setHits] = useState<Hit[] | null>(null);
  // Conversational: the Q&A thread. Follow-ups are answered with the prior turns as context; the
  // sources panel always reflects the latest turn.
  const [turns, setTurns] = useState<{ role: 'user' | 'assistant'; content: string }[]>([]);
  const [selectedIdx, setSelectedIdx] = useState<number | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);

  const previewHit = async (h: Hit) => {
    setPreview(null);
    setPreviewBusy(true);
    try {
      const doc = await apiFetch<{ current_revision?: { content_text?: string } }>(
        `/workspaces/${workspaceSlug}/documents/${h.document_id}`);
      const body = doc.current_revision?.content_text || '';
      setPreview(extractSection(body, h.heading) || h.snippet);
    } catch {
      setPreview(h.snippet);
    } finally {
      setPreviewBusy(false);
    }
  };

  const select = (i: number) => {
    setSelectedIdx(i);
    if (hits && hits[i]) previewHit(hits[i]);
  };

  const run = async (queryArg?: string) => {
    const query = (queryArg ?? q).trim();
    if (!query || busy) return;
    const history = turns;                       // prior turns → context for a follow-up
    setTurns((t) => [...t, { role: 'user', content: query }]);
    setQ('');
    setBusy(true);
    setSelectedIdx(null);
    setPreview(null);
    try {
      const r = await apiFetch<{ answer: string | null; results: Hit[] }>(
        `/workspaces/${workspaceSlug}/documents/search`,
        { method: 'POST', body: JSON.stringify({ query, answer: true, history }) });
      const results = r.results || [];
      setTurns((t) => [...t, { role: 'assistant',
        content: r.answer || 'No grounded answer for that — see the sources below.' }]);
      setHits(results);
      if (results.length) { setSelectedIdx(0); previewHit(results[0]); }   // auto-open the top hit
    } catch {
      setTurns((t) => [...t, { role: 'assistant', content: 'Search failed — try again.' }]);
      setHits([]);
    } finally {
      setBusy(false);
    }
  };

  // Opened from `/search <query>`: run that query once on mount. The empty-query "+"-menu open is a no-op.
  useEffect(() => {
    if (initialQuery && initialQuery.trim()) run(initialQuery);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const selected = selectedIdx != null && hits ? hits[selectedIdx] : null;

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><Search className="h-4 w-4" /> Search all specs</DialogTitle>
          <DialogDescription>
            Semantic search across every spec in this workspace — browse the matches, then open the one you want.
          </DialogDescription>
        </DialogHeader>

        <div className="flex items-center gap-2">
          <Input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') run(); }}
            placeholder={turns.length ? 'Ask a follow-up…' : 'e.g. how do we handle guest checkout?'}
            className="h-9"
            disabled={busy}
          />
          <Button onClick={() => run()} disabled={busy || !q.trim()} className="gap-1.5">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />} {turns.length ? 'Ask' : 'Search'}
          </Button>
        </div>

        {turns.length > 0 && (
          <div className="max-h-[28vh] space-y-2 overflow-auto rounded-md border bg-muted/20 p-3">
            {turns.map((t, i) => (
              t.role === 'user' ? (
                <p key={i} className="text-sm font-medium">{t.content}</p>
              ) : (
                <div key={i} className="flex gap-2 text-sm">
                  <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
                  <p className="whitespace-pre-wrap">{t.content}</p>
                </div>
              )
            ))}
            {busy && (
              <div className="flex items-center gap-1.5 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin" /> thinking…
              </div>
            )}
          </div>
        )}

        <div className="flex min-h-[45vh] gap-3">
          {/* Left: hit list */}
          <div className="max-h-[55vh] w-2/5 shrink-0 overflow-auto border-r pr-2">
            {hits === null ? (
              <p className="py-8 text-center text-xs text-muted-foreground">Type a phrase and hit Search.</p>
            ) : hits.length === 0 ? (
              <p className="py-8 text-center text-xs text-muted-foreground">No matches across the workspace.</p>
            ) : (
              <ul className="space-y-1">
                {hits.map((h, i) => (
                  <li key={`${h.document_id}-${i}`}>
                    <button
                      type="button"
                      onClick={() => select(i)}
                      className={`w-full rounded-md px-2 py-1.5 text-left transition ${
                        selectedIdx === i ? 'bg-accent' : 'hover:bg-accent/50'}`}
                    >
                      <div className="flex items-center gap-1.5 text-sm">
                        <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                        <span className="truncate font-medium">{h.doc_title || 'Untitled spec'}</span>
                        <span className="ml-auto shrink-0 text-[10px] text-muted-foreground">{Math.round(h.score * 100)}%</span>
                      </div>
                      {h.heading && <div className="truncate pl-5 text-[11px] text-muted-foreground">{h.heading}</div>}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {/* Right: preview of the selected hit */}
          <div className="max-h-[55vh] min-w-0 flex-1 overflow-auto">
            {!selected ? (
              <p className="py-8 text-center text-xs text-muted-foreground">Select a result to preview it here.</p>
            ) : (
              <>
                <div className="sticky top-0 z-10 flex items-center gap-2 border-b bg-background pb-2">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium">{selected.doc_title || 'Untitled spec'}</div>
                    {selected.heading && <div className="truncate text-[11px] text-muted-foreground">{selected.heading}</div>}
                  </div>
                  <Button size="sm" className="ml-auto shrink-0 gap-1"
                    onClick={() => { router.push(`/workspaces/${workspaceSlug}/docs/${selected.document_id}`); onClose(); }}>
                    Open spec <ArrowUpRight className="h-3.5 w-3.5" />
                  </Button>
                </div>
                {previewBusy ? (
                  <div className="flex justify-center py-10"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
                ) : (
                  <div className="prose prose-sm max-w-none pt-2 text-sm dark:prose-invert"
                    dangerouslySetInnerHTML={{ __html: renderMarkdown(preview || selected.snippet) }} />
                )}
              </>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
