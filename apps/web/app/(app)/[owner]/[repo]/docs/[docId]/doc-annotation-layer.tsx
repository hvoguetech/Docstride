'use client';

/**
 * Highlight-to-issue (atlas #540) — the read-only doc surface with annotation support.
 *
 * Wraps the rendered-markdown prose view. Select text → a floating "Create issue from selection"
 * button anchors the span (quoted text + prefix/suffix context + offsets) and creates an issue that
 * references it (POST …/annotations/issue). Existing annotations render as overlay highlights via the
 * CSS Custom Highlight API (no DOM surgery — safe alongside dangerouslySetInnerHTML). `#annotation=<id>`
 * scrolls to + flashes a span.
 *
 * Gated by the backend: if the annotations endpoint 404s (DOC_ANNOTATIONS_ENABLED off) the layer
 * degrades to a plain read-only view — no toolbar, no highlights.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { MessageSquarePlus } from 'lucide-react';

import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter, DialogDescription,
} from '@/components/ui/dialog';

const CONTEXT_LEN = 32;

interface Annotation {
  id: string;
  from_pos: number;
  to_pos: number;
  quoted_text: string;
  prefix: string | null;
  suffix: string | null;
  status: string;
  issue_numbers: number[];
}

interface PendingSelection {
  quoted_text: string;
  from_pos: number;
  to_pos: number;
  prefix: string;
  suffix: string;
  top: number;   // viewport coords for the floating button
  left: number;
}

function highlightApiAvailable(): boolean {
  return typeof window !== 'undefined' && 'Highlight' in window && !!(CSS as any).highlights;
}

/** Locate a stored annotation's span in the container by quote + prefix/suffix (disambiguates
 * duplicate quotes). Returns a DOM Range or null if the text no longer resolves (doc was edited). */
function findRange(container: HTMLElement, a: Pick<Annotation, 'quoted_text' | 'prefix' | 'suffix'>): Range | null {
  const quote = a.quoted_text;
  if (!quote) return null;
  const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
  const nodes: { node: Text; start: number }[] = [];
  let full = '';
  let node: Node | null;
  while ((node = walker.nextNode())) {
    const t = node as Text;
    nodes.push({ node: t, start: full.length });
    full += t.data;
  }
  const candidates: number[] = [];
  for (let i = full.indexOf(quote); i !== -1; i = full.indexOf(quote, i + 1)) candidates.push(i);
  if (candidates.length === 0) return null;
  let chosen = candidates[0];
  if (candidates.length > 1 && (a.prefix || a.suffix)) {
    chosen = candidates.find((c) => {
      const pre = full.slice(Math.max(0, c - (a.prefix?.length ?? 0)), c);
      const suf = full.slice(c + quote.length, c + quote.length + (a.suffix?.length ?? 0));
      return (!a.prefix || pre.endsWith(a.prefix)) && (!a.suffix || suf.startsWith(a.suffix));
    }) ?? candidates[0];
  }
  const locate = (off: number) => {
    for (let i = nodes.length - 1; i >= 0; i--) {
      if (off >= nodes[i].start) return { node: nodes[i].node, offset: off - nodes[i].start };
    }
    return { node: nodes[0].node, offset: 0 };
  };
  const s = locate(chosen);
  const e = locate(chosen + quote.length);
  try {
    const range = document.createRange();
    range.setStart(s.node, Math.min(s.offset, s.node.data.length));
    range.setEnd(e.node, Math.min(e.offset, e.node.data.length));
    return range;
  } catch {
    return null;
  }
}

export function DocAnnotationLayer({
  owner, repo, docId, html,
}: { owner: string; repo: string; docId: string; html: string }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const rangeById = useRef<Map<string, Range>>(new Map());
  const router = useRouter();
  const queryClient = useQueryClient();

  const queryKey = ['doc-annotations', owner, repo, docId];
  const { data: annotations, isError } = useApiQuery<Annotation[]>(
    queryKey,
    `/repos/${owner}/${repo}/documents/${docId}/annotations`,
    { retry: false }, // a 404 means the feature is off — don't hammer it
  );
  const featureOff = isError;

  const [pending, setPending] = useState<PendingSelection | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [submitting, setSubmitting] = useState(false);

  // Capture a text selection over the rendered doc → compute the anchor + button position.
  const onMouseUp = useCallback(() => {
    if (featureOff) return;
    const container = containerRef.current;
    const sel = window.getSelection();
    if (!container || !sel || sel.rangeCount === 0 || sel.isCollapsed) { setPending(null); return; }
    const range = sel.getRangeAt(0);
    if (!container.contains(range.commonAncestorContainer)) { setPending(null); return; }
    const quoted_text = sel.toString();
    if (!quoted_text.trim()) { setPending(null); return; }

    const pre = document.createRange();
    pre.selectNodeContents(container);
    pre.setEnd(range.startContainer, range.startOffset);
    const from_pos = pre.toString().length;
    const to_pos = from_pos + quoted_text.length;
    const full = container.textContent ?? '';
    const rect = range.getBoundingClientRect();
    setPending({
      quoted_text,
      from_pos,
      to_pos,
      prefix: full.slice(Math.max(0, from_pos - CONTEXT_LEN), from_pos),
      suffix: full.slice(to_pos, to_pos + CONTEXT_LEN),
      top: rect.top - 40,
      left: rect.left + rect.width / 2,
    });
  }, [featureOff]);

  // Render existing annotations as overlay highlights (CSS Custom Highlight API).
  useEffect(() => {
    const container = containerRef.current;
    rangeById.current.clear();
    if (!container || !annotations || !highlightApiAvailable()) return;
    const ranges: Range[] = [];
    for (const a of annotations) {
      const r = findRange(container, a);
      if (r) { ranges.push(r); rangeById.current.set(a.id, r); }
    }
    const highlights = (CSS as any).highlights;
    if (ranges.length) highlights.set('doc-annotation', new (window as any).Highlight(...ranges));
    else highlights.delete('doc-annotation');
    return () => highlights.delete('doc-annotation');
  }, [annotations, html]);

  // Deep-link: #annotation=<id> → scroll to + flash the span.
  useEffect(() => {
    if (!annotations || !highlightApiAvailable()) return;
    const m = /annotation=([0-9a-fA-F-]+)/.exec(window.location.hash);
    if (!m) return;
    const range = rangeById.current.get(m[1]);
    if (!range) return;
    (range.startContainer.parentElement as HTMLElement | null)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    const highlights = (CSS as any).highlights;
    highlights.set('doc-annotation-flash', new (window as any).Highlight(range));
    const t = setTimeout(() => highlights.delete('doc-annotation-flash'), 1800);
    return () => clearTimeout(t);
  }, [annotations]);

  function openDialog() {
    if (!pending) return;
    const snippet = pending.quoted_text.trim().replace(/\s+/g, ' ');
    setTitle(snippet.length > 72 ? `${snippet.slice(0, 72)}…` : snippet);
    setBody('');
    setDialogOpen(true);
  }

  async function createIssue() {
    if (!pending || !title.trim()) return;
    setSubmitting(true);
    try {
      const res = await apiFetch<{ issue_number: number; annotation_id: string }>(
        `/repos/${owner}/${repo}/documents/${docId}/annotations/issue`,
        {
          method: 'POST',
          body: JSON.stringify({
            annotation: {
              from_pos: pending.from_pos, to_pos: pending.to_pos,
              quoted_text: pending.quoted_text, prefix: pending.prefix, suffix: pending.suffix,
            },
            title: title.trim(),
            body: body.trim() || null,
          }),
        },
      );
      toast.success(`Created issue #${res.issue_number}`, {
        action: { label: 'Open', onClick: () => router.push(`/${owner}/${repo}/issues/${res.issue_number}`) },
      });
      setDialogOpen(false);
      setPending(null);
      window.getSelection()?.removeAllRanges();
      queryClient.invalidateQueries({ queryKey });
    } catch (e: any) {
      toast.error(e?.message || 'Failed to create issue');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="relative">
      {/* Highlight styling (scoped to this feature). */}
      <style>{`
        ::highlight(doc-annotation) { background-color: rgba(250, 204, 21, 0.35); }
        ::highlight(doc-annotation-flash) { background-color: rgba(250, 204, 21, 0.85); color: inherit; }
      `}</style>

      <div
        ref={containerRef}
        onMouseUp={onMouseUp}
        className="prose prose-sm dark:prose-invert max-w-none"
        dangerouslySetInnerHTML={{ __html: html }}
      />

      {/* Floating "create issue from selection" button. */}
      {pending && !dialogOpen && (
        <div
          className="fixed z-50 -translate-x-1/2"
          style={{ top: pending.top, left: pending.left }}
        >
          <Button size="sm" className="h-8 shadow-md" onMouseDown={(e) => e.preventDefault()} onClick={openDialog}>
            <MessageSquarePlus className="h-3.5 w-3.5 mr-1.5" />
            Create issue from selection
          </Button>
        </div>
      )}

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create issue from selection</DialogTitle>
            <DialogDescription>
              The new issue will reference the highlighted text in this document.
            </DialogDescription>
          </DialogHeader>
          {pending && (
            <blockquote className="border-l-2 border-yellow-400 pl-3 text-sm text-muted-foreground line-clamp-3">
              {pending.quoted_text}
            </blockquote>
          )}
          <div className="space-y-3">
            <Input
              autoFocus
              placeholder="Issue title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
            <Textarea
              placeholder="Add more detail (optional)"
              value={body}
              onChange={(e) => setBody(e.target.value)}
              rows={4}
            />
          </div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setDialogOpen(false)} disabled={submitting}>Cancel</Button>
            <Button onClick={createIssue} disabled={submitting || !title.trim()}>
              {submitting ? 'Creating…' : 'Create issue'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
