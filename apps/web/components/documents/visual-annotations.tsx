'use client';

/**
 * VisualAnnotations — comments on the VISUAL parts of a document (mockups, diagrams, data models,
 * sketches, tables), which have no line of text for a highlight to sit on. Rendered by the reading
 * surface as an overlay layer over its body:
 *
 *   • every visual block gets a small bar at its top-right: numbered chips for its comment threads
 *     (click → the thread opens under the block), "Comment" (a comment on the whole block) and, for a
 *     mockup, "Point" — click an element inside the mockup to comment on just that element;
 *   • inside a mockup, numbered pins mark the commented elements (annotation-bridge.ts draws them).
 *
 * Anchors are lib/visual-anchor's `[Mockup: Checkout] #hash[ › element @path]`, stored as the comment's
 * `anchor_text`, so batch review, the Comments rail and the agent (get_document_review) all see them.
 */

import { useCallback, useEffect, useState, type RefObject } from 'react';
import { Crosshair, History, MessageSquarePlus, X } from 'lucide-react';
import { MOCKUP_POINT_EVENT, blockHash, elementAnchor, parseVisualAnchor, tableLabel, visualAnchor, type VisualKind } from '@/lib/visual-anchor';

export interface VisualThread { topId: string; anchor: string; resolved: boolean; pending: boolean }

interface Block {
  el: HTMLElement; kind: VisualKind; hash: string; anchor: string;
  top: number; right: number;
  /** `changed`: the comment was made on an earlier version of this block (its fingerprint differs). */
  items: { topId: string; n: number; resolved: boolean; pending: boolean; changed: boolean; selector?: string }[];
}

const KIND_NOUN: Record<VisualKind, string> = { mockup: 'mockup', mermaid: 'diagram', datamodel: 'data model', excalidraw: 'sketch', table: 'table' };

/** Tables aren't fences, so they get their fingerprint + label from the DOM (stable while the table is). */
function stampTables(root: HTMLElement) {
  for (const table of Array.from(root.querySelectorAll('table'))) {
    const host = (table.parentElement?.classList.contains('overflow-x-auto') ? table.parentElement : table) as HTMLElement;
    if (host.dataset.blockHash) continue;
    host.dataset.blockKind = 'table';
    host.dataset.blockHash = blockHash(table.textContent ?? '');
    host.dataset.blockLabel = tableLabel(table as HTMLTableElement);
  }
}

export function VisualAnnotations({
  bodyRef, wrapRef, threads, version, canComment, onComment, onOpenThread,
}: {
  bodyRef: RefObject<HTMLDivElement | null>;
  wrapRef: RefObject<HTMLDivElement | null>;
  /** Top-level threads, oldest first (numbering follows it). */
  threads: VisualThread[];
  /** Changes whenever the rendered body changes, so blocks are re-collected. */
  version: unknown;
  canComment: boolean;
  onComment: (blockEl: HTMLElement, anchor: string) => void;
  onOpenThread: (blockEl: HTMLElement, topId: string) => void;
}) {
  const [blocks, setBlocks] = useState<Block[]>([]);
  const [picking, setPicking] = useState<HTMLElement | null>(null);

  const collect = useCallback(() => {
    const root = bodyRef.current;
    const wrap = wrapRef.current;
    if (!root || !wrap) return;
    stampTables(root);
    const w = wrap.getBoundingClientRect();
    const parsed = threads.map((t) => ({ t, p: parseVisualAnchor(t.anchor) })).filter((x) => x.p);
    const found = Array.from(root.querySelectorAll<HTMLElement>('[data-block-hash]')).map((el) => {
      const kind = el.dataset.blockKind as VisualKind;
      const hash = el.dataset.blockHash!;
      const anchor = visualAnchor(kind, el.dataset.blockLabel || kind, hash);
      return { el, kind, hash, anchor, head: parseVisualAnchor(anchor)?.head ?? '' };
    });
    // Which block each thread belongs to. Its exact version first; when the block has since been
    // rewritten (an agent's revision), the block with the same kind + label, else the only block of
    // that kind — so the comment stays on the mockup it was about, marked as made on an earlier version.
    const owner = new Map<string, { i: number; changed: boolean }>();
    for (const { t, p } of parsed) {
      let i = found.findIndex((b) => b.hash === p!.hash);
      if (i >= 0) { owner.set(t.topId, { i, changed: false }); continue; }
      i = found.findIndex((b) => b.head === p!.head);
      if (i < 0) {
        const kindLabel = p!.head.split(':')[0];
        const same = found.flatMap((b, j) => (b.head.split(':')[0] === kindLabel ? [j] : []));
        if (same.length === 1) i = same[0];
      }
      if (i >= 0) owner.set(t.topId, { i, changed: true });
    }
    const next: Block[] = found.map((b, bi) => {
      const r = b.el.getBoundingClientRect();
      const items = parsed.filter((x) => owner.get(x.t.topId)?.i === bi)
        .map((x, i) => ({ topId: x.t.topId, n: i + 1, resolved: x.t.resolved, pending: x.t.pending,
          changed: owner.get(x.t.topId)!.changed, selector: x.p!.element?.selector }));
      return { el: b.el, kind: b.kind, hash: b.hash, anchor: b.anchor, top: r.top - w.top, right: r.right - w.left, items };
    });
    setBlocks((cur) => (cur.length === next.length && cur.every((b, i) => b.el === next[i].el && b.top === next[i].top
      && b.right === next[i].right && JSON.stringify(b.items) === JSON.stringify(next[i].items)) ? cur : next));
  }, [bodyRef, wrapRef, threads]);

  // A passive effect, not a layout effect: the wrapper's ref (a parent) is attached only after the
  // children's layout effects have run, so measuring there would see no wrapper on first mount.
  useEffect(() => { collect(); }, [collect, version]);
  // Diagrams and mockups render asynchronously and change the body's height: re-measure on resize.
  useEffect(() => {
    const root = bodyRef.current;
    if (!root || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => collect());
    ro.observe(root);
    window.addEventListener('resize', collect);
    return () => { ro.disconnect(); window.removeEventListener('resize', collect); };
  }, [bodyRef, collect]);

  // — the mockup frames: pins in, picks / pin clicks out —
  const frameOf = (b: Block) => b.el.querySelector<HTMLIFrameElement>('iframe[data-mockup-frame]');
  const sendPins = useCallback((b: Block) => {
    const pins = b.items.filter((i) => i.selector).map((i) => ({ id: i.topId, n: i.n, selector: i.selector, resolved: i.resolved, pending: i.pending }));
    frameOf(b)?.contentWindow?.postMessage({ target: 'docstride-mockup', type: 'pins', pins }, '*');
  }, []);
  useEffect(() => { blocks.filter((b) => b.kind === 'mockup').forEach(sendPins); }, [blocks, sendPins]);

  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      const d = e.data;
      if (!d || d.source !== 'docstride-mockup') return;
      const b = blocks.find((x) => x.kind === 'mockup' && frameOf(x)?.contentWindow === e.source);
      if (!b) return;                       // not one of this document's mockups
      if (d.type === 'ready') sendPins(b);
      else if (d.type === 'picked' && typeof d.description === 'string' && typeof d.selector === 'string') {
        setPicking(null);
        onComment(b.el, elementAnchor(b.anchor, d.description.slice(0, 80), d.selector.slice(0, 400)));
      } else if (d.type === 'cancelled') setPicking(null);
      else if (d.type === 'open' && b.items.some((i) => i.topId === d.id)) onOpenThread(b.el, d.id);
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [blocks, sendPins, onComment, onOpenThread]);

  const startPick = (b: Block) => {
    setPicking(b.el);
    frameOf(b)?.contentWindow?.postMessage({ target: 'docstride-mockup', type: 'pick' }, '*');
  };
  // The full-size mockup view covers this layer's bar, so it asks for "Point" with an event instead.
  useEffect(() => {
    const root = bodyRef.current;
    if (!root || !canComment) return;
    const onPoint = (e: Event) => {
      const b = blocks.find((x) => x.kind === 'mockup' && x.el.contains(e.target as Node));
      if (b) startPick(b);
    };
    root.addEventListener(MOCKUP_POINT_EVENT, onPoint);
    root.dataset.visualCommentable = '';      // lets a mockup viewer know to offer "Point"
    return () => { root.removeEventListener(MOCKUP_POINT_EVENT, onPoint); delete root.dataset.visualCommentable; };
  });
  const cancelPick = useCallback(() => {
    const b = blocks.find((x) => x.el === picking);
    if (b) frameOf(b)?.contentWindow?.postMessage({ target: 'docstride-mockup', type: 'cancel' }, '*');
    setPicking(null);
  }, [blocks, picking]);
  useEffect(() => {
    if (!picking) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') cancelPick(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [picking, cancelPick]);

  return (
    <>
      {blocks.map((b) => (b.items.length > 0 || canComment) && (
        <div key={`${b.hash}:${b.top}`} data-visual-bar={b.kind}
          className="absolute z-20 flex -translate-x-full items-center gap-1 rounded-lg border border-border bg-card/95 px-1 py-0.5 shadow-sm backdrop-blur"
          style={{ top: b.top + 6, left: b.right - 6 }}>
          {b.items.map((i) => (
            <button key={i.topId} type="button" onClick={() => onOpenThread(b.el, i.topId)} data-thread={i.topId}
              title={`Comment ${i.n}${i.selector ? ' (on an element)' : ''}${i.pending ? ' — pending, only you can see it' : ''}${
                i.changed ? ` — made on an earlier version of this ${KIND_NOUN[b.kind]}` : ''}`}
              aria-label={`Open comment ${i.n}${i.changed ? ' (on an earlier version)' : ''}`} data-changed={i.changed || undefined}
              className={`relative grid h-5 min-w-5 place-items-center rounded-full px-1 text-[10.5px] font-semibold ${
                i.pending ? 'border border-dashed border-primary text-primary'
                  : i.resolved ? 'bg-muted text-muted-foreground' : 'bg-warning text-white'}`}>
              {i.n}
              {i.changed && <History aria-hidden className="absolute -right-1 -top-1 h-2.5 w-2.5 rounded-full bg-card text-muted-foreground" />}
            </button>
          ))}
          {canComment && picking !== b.el && (
            <>
              <button type="button" onClick={() => onComment(b.el, b.anchor)}
                title={`Comment on this ${KIND_NOUN[b.kind]}`} aria-label="Comment on this block"
                className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11.5px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground">
                <MessageSquarePlus aria-hidden className="h-3.5 w-3.5" /> Comment
              </button>
              {b.kind === 'mockup' && frameOf(b) && (
                <button type="button" onClick={() => startPick(b)}
                  title="Click an element in the mockup to comment on it" aria-label="Point at an element to comment"
                  className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11.5px] font-medium text-muted-foreground hover:bg-muted hover:text-foreground">
                  <Crosshair aria-hidden className="h-3.5 w-3.5" /> Point
                </button>
              )}
            </>
          )}
          {picking === b.el && (
            <span className="inline-flex items-center gap-1.5 whitespace-nowrap px-1.5 text-[11.5px] font-medium text-primary">
              <Crosshair aria-hidden className="h-3.5 w-3.5" /> Click an element in the mockup
              <button type="button" onClick={cancelPick} aria-label="Cancel pointing" title="Cancel (Esc)"
                className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"><X className="h-3 w-3" /></button>
            </span>
          )}
        </div>
      ))}
    </>
  );
}
