'use client';

/**
 * WorkspaceSearchDialog — workspace-wide semantic search over spec content (atlas). Posts to
 * /workspaces/{slug}/documents/search, which embeds the query and returns the nearest chunks across
 * every spec — so you can find a term, a scenario, or any content without knowing which spec it's in.
 * Clicking a hit opens that spec.
 */

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Loader2, Search, FileText } from 'lucide-react';

type Hit = { document_id: string; doc_title: string | null; heading: string | null; snippet: string; score: number };

export function WorkspaceSearchDialog({
  workspaceSlug, onClose,
}: {
  workspaceSlug: string;
  onClose: () => void;
}) {
  const router = useRouter();
  const [q, setQ] = useState('');
  const [busy, setBusy] = useState(false);
  const [hits, setHits] = useState<Hit[] | null>(null);

  const run = async () => {
    const query = q.trim();
    if (!query || busy) return;
    setBusy(true);
    try {
      const r = await apiFetch<{ results: Hit[] }>(`/workspaces/${workspaceSlug}/documents/search`,
        { method: 'POST', body: JSON.stringify({ query }) });
      setHits(r.results || []);
    } catch {
      setHits([]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><Search className="h-4 w-4" /> Search all specs</DialogTitle>
          <DialogDescription>
            Semantic search across every spec in this workspace — find a term, a scenario, or any content.
          </DialogDescription>
        </DialogHeader>

        <div className="flex items-center gap-2">
          <Input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') run(); }}
            placeholder="e.g. how do we handle guest checkout?"
            className="h-9"
            disabled={busy}
          />
          <Button onClick={run} disabled={busy || !q.trim()} className="gap-1.5">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />} Search
          </Button>
        </div>

        <div className="max-h-[55vh] overflow-auto">
          {hits === null ? (
            <p className="py-8 text-center text-xs text-muted-foreground">Type a phrase and hit Search.</p>
          ) : hits.length === 0 ? (
            <p className="py-8 text-center text-xs text-muted-foreground">No matches across the workspace.</p>
          ) : (
            <ul className="space-y-1.5">
              {hits.map((h, i) => (
                <li key={`${h.document_id}-${i}`}>
                  <button
                    type="button"
                    onClick={() => { router.push(`/workspaces/${workspaceSlug}/docs/${h.document_id}`); onClose(); }}
                    className="w-full rounded-md border px-3 py-2 text-left transition hover:bg-accent"
                  >
                    <div className="flex items-center gap-2 text-sm">
                      <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                      <span className="truncate font-medium">{h.doc_title || 'Untitled spec'}</span>
                      {h.heading && <span className="truncate text-xs text-muted-foreground">· {h.heading}</span>}
                      <span className="ml-auto shrink-0 text-[10px] text-muted-foreground">{Math.round(h.score * 100)}%</span>
                    </div>
                    <p className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{h.snippet}</p>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
