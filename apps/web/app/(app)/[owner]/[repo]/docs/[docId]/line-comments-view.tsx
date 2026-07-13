'use client';

import { useMemo, useRef, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { toast } from 'sonner';

// GitHub-style line-range review comments (atlas #254). Renders the current revision's content
// with a line-number gutter; drag across line numbers to select a span, then leave a comment
// anchored to (document, revision, line_start–line_end). Existing line-anchored comments render
// inline as threads with a resolve toggle. Reuses the existing doc-comments query + endpoints.

type LineComment = {
  id: string;
  body: string;
  author_username: string;
  resolved: boolean;
  line_start: number | null;
  line_end: number | null;
  revision_number: number | null;
  created_at: string;
};

export function LineCommentsView({
  owner,
  repo,
  docId,
  content,
  revisionNumber,
}: {
  owner: string;
  repo: string;
  docId: string;
  content: string;
  revisionNumber: number;
}) {
  const qc = useQueryClient();
  const { data: comments } = useApiQuery<LineComment[]>(
    queryKeys.docs.comments(owner, repo, docId),
    `/repos/${owner}/${repo}/documents/${docId}/comments`,
  );
  const lines = useMemo(() => content.split('\n'), [content]);

  // Line-anchored comments grouped by their end line (where the thread renders).
  const byLine = useMemo(() => {
    const m = new Map<number, LineComment[]>();
    for (const c of comments || []) {
      if (c.line_start == null || c.line_end == null) continue;
      const arr = m.get(c.line_end) ?? [];
      arr.push(c);
      m.set(c.line_end, arr);
    }
    return m;
  }, [comments]);

  const [sel, setSel] = useState<{ start: number; end: number } | null>(null);
  const dragging = useRef(false);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);

  const norm = (s: { start: number; end: number }) => ({ start: Math.min(s.start, s.end), end: Math.max(s.start, s.end) });
  const s = sel ? norm(sel) : null;
  const inSel = (ln: number) => !!s && ln >= s.start && ln <= s.end;

  const submit = async () => {
    if (!s || !draft.trim() || busy) return;
    setBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/comments`, {
        method: 'POST',
        body: JSON.stringify({ body: draft.trim(), line_start: s.start, line_end: s.end, revision_number: revisionNumber }),
      });
      setDraft('');
      setSel(null);
      qc.invalidateQueries({ queryKey: queryKeys.docs.comments(owner, repo, docId) });
      toast.success(`Commented on lines ${s.start}–${s.end}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to add comment');
    } finally {
      setBusy(false);
    }
  };

  const toggleResolve = async (id: string) => {
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/comments/${id}/resolve`, { method: 'PATCH' });
      qc.invalidateQueries({ queryKey: queryKeys.docs.comments(owner, repo, docId) });
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to update comment');
    }
  };

  const endDrag = () => { dragging.current = false; };

  return (
    <div
      className="overflow-hidden rounded-md border font-mono text-xs"
      onMouseUp={endDrag}
      onMouseLeave={endDrag}
    >
      <div className="border-b bg-muted/30 px-3 py-1.5 font-sans text-xs text-muted-foreground">
        Reviewing v{revisionNumber} — drag line numbers to select a range, then comment.
      </div>

      {lines.map((text, i) => {
        const ln = i + 1;
        const threads = byLine.get(ln) || [];
        return (
          <div key={ln}>
            <div className={cn('group flex items-start', inSel(ln) ? 'bg-primary/10' : 'hover:bg-accent/30')}>
              <button
                type="button"
                onMouseDown={(e) => { e.preventDefault(); dragging.current = true; setSel({ start: ln, end: ln }); }}
                onMouseEnter={() => { if (dragging.current) setSel((p) => (p ? { ...p, end: ln } : { start: ln, end: ln })); }}
                className="w-12 shrink-0 select-none border-r py-0.5 pr-2 text-right text-muted-foreground hover:bg-accent hover:text-foreground"
                title="Drag to select lines"
              >
                {ln}
              </button>
              <pre className="flex-1 overflow-x-auto whitespace-pre-wrap px-3 py-0.5">{text || ' '}</pre>
            </div>

            {/* Composer, anchored just after the end of the current selection */}
            {s && s.end === ln && (
              <div className="border-y bg-muted/20 p-2 font-sans">
                <div className="mb-1 text-[11px] text-muted-foreground">
                  Comment on lines {s.start}{s.end !== s.start ? `–${s.end}` : ''}
                </div>
                <Textarea
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  rows={2}
                  autoFocus
                  placeholder="Leave a review comment…"
                  className="text-sm"
                />
                <div className="mt-1.5 flex justify-end gap-2">
                  <Button variant="ghost" size="sm" onClick={() => { setSel(null); setDraft(''); }}>Cancel</Button>
                  <Button size="sm" onClick={submit} disabled={busy || !draft.trim()}>
                    {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Comment'}
                  </Button>
                </div>
              </div>
            )}

            {/* Existing threads anchored to this line */}
            {threads.length > 0 && (
              <div className="space-y-2 border-y bg-muted/10 px-3 py-2 font-sans">
                {threads.map((c) => (
                  <div key={c.id} className={cn('rounded border bg-background p-2', c.resolved && 'opacity-60')}>
                    <div className="mb-0.5 flex items-center gap-2 text-[11px] text-muted-foreground">
                      <span className="font-medium text-foreground">{c.author_username}</span>
                      <span>
                        lines {c.line_start}{c.line_end !== c.line_start ? `–${c.line_end}` : ''}
                      </span>
                      {c.revision_number !== revisionNumber && (
                        <span className="rounded bg-muted px-1" title="Anchored to a different revision — line numbers may have shifted">
                          v{c.revision_number}
                        </span>
                      )}
                      {c.resolved && <span className="text-green-600 dark:text-green-500">resolved</span>}
                      <button type="button" className="ml-auto hover:text-foreground" onClick={() => toggleResolve(c.id)}>
                        {c.resolved ? 'Reopen' : 'Resolve'}
                      </button>
                    </div>
                    <div className="whitespace-pre-wrap text-sm">{c.body}</div>
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
