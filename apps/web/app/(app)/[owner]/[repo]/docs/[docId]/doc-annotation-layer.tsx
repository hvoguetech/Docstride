'use client';

/**
 * Highlight-to-issue (atlas #540) — the read-only doc surface with annotation support.
 *
 * P1: select text → "Create issue from selection" (anchors the span, creates a linked issue);
 * existing annotations render as overlay highlights (CSS Custom Highlight API).
 * P2: click a highlight → popover with the linked issue(s) + resolve (two-way nav); annotations the
 * client can't place (text changed) surface as "needs attention"; a server-`stale` annotation the
 * client CAN locate is silently re-anchored (POST …/reanchor) so state self-heals.
 *
 * Gated by the backend: if the annotations endpoint 404s (DOC_ANNOTATIONS_ENABLED off) the layer
 * degrades to a plain read-only view.
 */

import { useCallback, useEffect, useRef, useState, type MouseEvent as ReactMouseEvent } from 'react';
import { useMermaidHydration } from '@/components/editors/mermaid/hydrated-html';
import { useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { MessageSquarePlus, ExternalLink, AlertTriangle, X } from 'lucide-react';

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

interface Located { start: number; end: number; range: Range; }

interface PendingSelection {
  quoted_text: string;
  from_pos: number;
  to_pos: number;
  prefix: string;
  suffix: string;
  top: number;
  left: number;
}

interface ActivePopover { ann: Annotation; top: number; left: number; }

function highlightApiAvailable(): boolean {
  return typeof window !== 'undefined' && 'Highlight' in window && !!(CSS as any).highlights;
}

/** Locate a stored annotation's span in the container by quote + prefix/suffix (disambiguates
 * duplicate quotes). Returns global text offsets + a DOM Range, or null if the text no longer
 * resolves (doc edited beyond recognition). */
function locate(container: HTMLElement, a: Pick<Annotation, 'quoted_text' | 'prefix' | 'suffix'>): Located | null {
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
  const at = (off: number) => {
    for (let i = nodes.length - 1; i >= 0; i--) {
      if (off >= nodes[i].start) return { node: nodes[i].node, offset: off - nodes[i].start };
    }
    return { node: nodes[0].node, offset: 0 };
  };
  const s = at(chosen);
  const e = at(chosen + quote.length);
  try {
    const range = document.createRange();
    range.setStart(s.node, Math.min(s.offset, s.node.data.length));
    range.setEnd(e.node, Math.min(e.offset, e.node.data.length));
    return { start: chosen, end: chosen + quote.length, range };
  } catch {
    return null;
  }
}

/** Global text offset of a click point within the container (for hit-testing highlights). */
function offsetAtPoint(container: HTMLElement, x: number, y: number): number | null {
  let range: Range | null = null;
  const doc = document as any;
  if (doc.caretRangeFromPoint) {
    range = doc.caretRangeFromPoint(x, y);
  } else if (doc.caretPositionFromPoint) {
    const p = doc.caretPositionFromPoint(x, y);
    if (p) { range = document.createRange(); range.setStart(p.offsetNode, p.offset); }
  }
  if (!range || !container.contains(range.startContainer)) return null;
  const pre = document.createRange();
  pre.selectNodeContents(container);
  pre.setEnd(range.startContainer, range.startOffset);
  return pre.toString().length;
}

export function DocAnnotationLayer({
  owner, repo, docId, html,
}: { owner: string; repo: string; docId: string; html: string }) {
  const containerRef = useRef<HTMLDivElement>(null);
  // ```mermaid blocks are drawn in shadow roots beside their (hidden) source, so the light-DOM
  // text that annotations are anchored to is unchanged.
  useMermaidHydration(containerRef, html);
  const anchorsRef = useRef<Map<string, Located>>(new Map());
  const reanchoredRef = useRef<Set<string>>(new Set());
  const router = useRouter();
  const queryClient = useQueryClient();

  const queryKey = ['doc-annotations', owner, repo, docId];
  const basePath = `/repos/${owner}/${repo}/documents/${docId}/annotations`;
  const { data: annotations, isError } = useApiQuery<Annotation[]>(queryKey, basePath, { retry: false });
  const featureOff = isError;

  const [pending, setPending] = useState<PendingSelection | null>(null);
  const [popover, setPopover] = useState<ActivePopover | null>(null);
  const [unplaced, setUnplaced] = useState<Annotation[]>([]);
  const [showUnplaced, setShowUnplaced] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const invalidate = useCallback(
    () => queryClient.invalidateQueries({ queryKey }),
    [queryClient, owner, repo, docId], // eslint-disable-line react-hooks/exhaustive-deps
  );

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
      quoted_text, from_pos, to_pos,
      prefix: full.slice(Math.max(0, from_pos - CONTEXT_LEN), from_pos),
      suffix: full.slice(to_pos, to_pos + CONTEXT_LEN),
      top: rect.top - 40, left: rect.left + rect.width / 2,
    });
  }, [featureOff]);

  // Click a highlight → open its popover (linked issues + resolve). Ignored while selecting text.
  const onClick = useCallback((e: ReactMouseEvent) => {
    if (featureOff || !annotations) return;
    const sel = window.getSelection();
    if (sel && !sel.isCollapsed) return; // that's a selection, not a highlight click
    const container = containerRef.current;
    if (!container) return;
    const off = offsetAtPoint(container, e.clientX, e.clientY);
    if (off == null) { setPopover(null); return; }
    const hit = annotations.find((a) => {
      const loc = anchorsRef.current.get(a.id);
      return loc && off >= loc.start && off <= loc.end;
    });
    setPopover(hit ? { ann: hit, top: e.clientY + 8, left: e.clientX } : null);
  }, [featureOff, annotations]);

  // Render highlights + hit-test map; self-heal server-`stale` spans the client can locate.
  useEffect(() => {
    const container = containerRef.current;
    anchorsRef.current.clear();
    if (!container || !annotations) { setUnplaced([]); return; }
    const ranges: Range[] = [];
    const missed: Annotation[] = [];
    const healed: Annotation[] = [];
    for (const a of annotations) {
      const loc = locate(container, a);
      if (loc) {
        anchorsRef.current.set(a.id, loc);
        ranges.push(loc.range);
        if (a.status === 'stale' && !reanchoredRef.current.has(a.id)) healed.push(a);
      } else {
        missed.push(a);
      }
    }
    setUnplaced(missed);
    if (highlightApiAvailable()) {
      const highlights = (CSS as any).highlights;
      if (ranges.length) highlights.set('doc-annotation', new (window as any).Highlight(...ranges));
      else highlights.delete('doc-annotation');
    }
    // Persist re-anchors for spans the server flagged stale but we can place (e.g. formatted text).
    if (healed.length) {
      const full = container.textContent ?? '';
      Promise.all(healed.map((a) => {
        reanchoredRef.current.add(a.id);
        const loc = anchorsRef.current.get(a.id)!;
        return apiFetch(`${basePath}/${a.id}/reanchor`, {
          method: 'POST',
          body: JSON.stringify({
            from_pos: loc.start, to_pos: loc.end,
            prefix: full.slice(Math.max(0, loc.start - CONTEXT_LEN), loc.start),
            suffix: full.slice(loc.end, loc.end + CONTEXT_LEN),
          }),
        }).catch(() => undefined);
      })).then(() => invalidate());
    }
    return () => { if (highlightApiAvailable()) (CSS as any).highlights.delete('doc-annotation'); };
  }, [annotations, html, basePath, invalidate]);

  // Deep-link: #annotation=<id> → scroll to + flash the span.
  useEffect(() => {
    if (!annotations || !highlightApiAvailable()) return;
    const m = /annotation=([0-9a-fA-F-]+)/.exec(window.location.hash);
    if (!m) return;
    const loc = anchorsRef.current.get(m[1]);
    if (!loc) return;
    (loc.range.startContainer.parentElement as HTMLElement | null)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    const highlights = (CSS as any).highlights;
    highlights.set('doc-annotation-flash', new (window as any).Highlight(loc.range));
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
      const res = await apiFetch<{ issue_number: number; annotation_id: string }>(`${basePath}/issue`, {
        method: 'POST',
        body: JSON.stringify({
          annotation: {
            from_pos: pending.from_pos, to_pos: pending.to_pos,
            quoted_text: pending.quoted_text, prefix: pending.prefix, suffix: pending.suffix,
          },
          title: title.trim(), body: body.trim() || null,
        }),
      });
      toast.success(`Created issue #${res.issue_number}`, {
        action: { label: 'Open', onClick: () => router.push(`/${owner}/${repo}/issues/${res.issue_number}`) },
      });
      setDialogOpen(false);
      setPending(null);
      window.getSelection()?.removeAllRanges();
      invalidate();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to create issue');
    } finally {
      setSubmitting(false);
    }
  }

  async function resolve(id: string) {
    try {
      await apiFetch(`${basePath}/${id}/resolve`, { method: 'POST' });
      setPopover(null);
      invalidate();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to resolve');
    }
  }

  return (
    <div className="relative">
      <style>{`
        ::highlight(doc-annotation) { background-color: rgba(250, 204, 21, 0.35); }
        ::highlight(doc-annotation-flash) { background-color: rgba(250, 204, 21, 0.85); color: inherit; }
      `}</style>

      {/* Stale banner: annotations whose text changed so we can't place them. */}
      {!featureOff && unplaced.length > 0 && (
        <div className="mb-3 rounded-md border border-amber-300 bg-amber-50 dark:bg-amber-950/30 px-3 py-2 text-xs">
          <button className="flex items-center gap-1.5 font-medium text-amber-800 dark:text-amber-300"
            onClick={() => setShowUnplaced((v) => !v)}>
            <AlertTriangle className="h-3.5 w-3.5" />
            {unplaced.length} highlight{unplaced.length > 1 ? 's' : ''} need attention — the text changed
          </button>
          {showUnplaced && (
            <ul className="mt-2 space-y-1.5">
              {unplaced.map((a) => (
                <li key={a.id} className="flex items-center justify-between gap-2">
                  <span className="truncate italic text-muted-foreground">“{a.quoted_text}”</span>
                  <span className="flex items-center gap-2 shrink-0">
                    {a.issue_numbers.map((n) => (
                      <a key={n} className="text-blue-600 hover:underline"
                        href={`/${owner}/${repo}/issues/${n}`}>#{n}</a>
                    ))}
                    <button className="text-muted-foreground hover:text-foreground" onClick={() => resolve(a.id)}>
                      Resolve
                    </button>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div
        ref={containerRef}
        onMouseUp={onMouseUp}
        onClick={onClick}
        className="prose prose-sm dark:prose-invert max-w-none"
        dangerouslySetInnerHTML={{ __html: html }}
      />

      {/* Floating "create issue from selection" button. */}
      {pending && !dialogOpen && (
        <div className="fixed z-50 -translate-x-1/2" style={{ top: pending.top, left: pending.left }}>
          <Button size="sm" className="h-8 shadow-md" onMouseDown={(e) => e.preventDefault()} onClick={openDialog}>
            <MessageSquarePlus className="h-3.5 w-3.5 mr-1.5" />
            Create issue from selection
          </Button>
        </div>
      )}

      {/* Clicked-highlight popover: linked issue(s) + resolve. */}
      {popover && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setPopover(null)} />
          <div className="fixed z-50 w-60 rounded-md border bg-popover p-3 shadow-md text-sm"
            style={{ top: popover.top, left: popover.left }}>
            <div className="flex items-center justify-between mb-2">
              <span className="font-medium">{popover.ann.status === 'stale' ? 'Highlight (text changed)' : 'Highlight'}</span>
              <button onClick={() => setPopover(null)} className="text-muted-foreground hover:text-foreground">
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            {popover.ann.issue_numbers.length > 0 ? (
              <ul className="space-y-1">
                {popover.ann.issue_numbers.map((n) => (
                  <li key={n}>
                    <a className="flex items-center gap-1 text-blue-600 hover:underline"
                      href={`/${owner}/${repo}/issues/${n}`}>
                      <ExternalLink className="h-3 w-3" /> Issue #{n}
                    </a>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-muted-foreground">No linked issue.</p>
            )}
            <div className="mt-2 pt-2 border-t">
              <button className="text-xs text-muted-foreground hover:text-foreground" onClick={() => resolve(popover.ann.id)}>
                Resolve highlight
              </button>
            </div>
          </div>
        </>
      )}

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create issue from selection</DialogTitle>
            <DialogDescription>The new issue will reference the highlighted text in this document.</DialogDescription>
          </DialogHeader>
          {pending && (
            <blockquote className="border-l-2 border-yellow-400 pl-3 text-sm text-muted-foreground line-clamp-3">
              {pending.quoted_text}
            </blockquote>
          )}
          <div className="space-y-3">
            <Input autoFocus placeholder="Issue title" value={title} onChange={(e) => setTitle(e.target.value)} />
            <Textarea placeholder="Add more detail (optional)" value={body} onChange={(e) => setBody(e.target.value)} rows={4} />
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
