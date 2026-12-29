'use client';

/**
 * DocumentReadingSurface — the document body with its collaboration rendered ON the document:
 *
 *   • anchored comments appear as inline highlights (with a count badge) exactly where they were
 *     made; clicking one opens its thread (replies + resolve) right there;
 *   • hovering a line shows a comment button in the gutter, and selecting any text pops a small menu
 *     ("Add comment" or "Add to chat"). Either opens the GitHub-style comment box right under that
 *     line, anchored to the line's (or the selection's) text;
 *   • a pending track-changes suggestion (POST …/suggestions) renders inline as an Approve / Reject
 *     diff card in place of the line it edits — the same card an AI edit uses, attributed to its
 *     author (e.g. Bob). Approve calls the human-gated accept endpoint (splices a new revision).
 *
 *   • visual blocks (mockups, diagrams, data models, sketches, tables) take comments too: a bar on each
 *     block has "Comment" and, for a mockup, "Point" (click an element inside it). See visual-annotations.
 *
 *   • batch review: "Add to review" keeps a comment as a private draft (dashed highlight) instead of
 *     posting it. A bar at the bottom counts the drafts; "Submit review" sends them all at once with an
 *     optional summary (POST …/comments/submit-review), so an agent gets one batch of feedback
 *     (ros MCP get_document_review) and revises the document once.
 *
 * All writes hit the existing workspace document APIs (comments / suggestions); after each we refetch.
 * The markdown is split into segments so a suggestion card can sit exactly at its anchored line.
 */

import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useApi, apiFetch } from '@/lib/use-api';
import { renderMarkdown } from '@/lib/render-markdown';
import { useMermaidHydration } from './use-mermaid-hydration';
import { useVisualBlockHydration } from './use-visual-block-hydration';
import { CommentComposer } from './comment-composer';
import { CommentFiles, type CommentFileItem } from './comment-files';
import { blockText, boxAnchorFor, commentableBlock, markAcrossTags, ownHeight } from './comment-anchor';
import { VisualAnnotations, type VisualThread } from './visual-annotations';
import { describeVisualAnchor, parseVisualAnchor } from '@/lib/visual-anchor';
import { cn } from '@/lib/utils';
import { toast } from 'sonner';
import { relativeTime as when } from '@/lib/relative-time';
import { slugifyHeading } from '@/components/documents/doc-outline-rail';
import { MessageSquare, MessageSquarePlus, Sparkles, X, Check, Ban, CornerDownRight, ListChecks, Loader2, History } from 'lucide-react';

interface DocComment {
  id: string; parent_comment_id: string | null; body: string;
  author_username?: string; resolved?: boolean; anchor_text?: string | null; created_at?: string;
  attachments?: CommentFileItem[];
  /** An unsubmitted batch-review draft. The API only returns the caller's own drafts. */
  pending?: boolean;
}
interface Suggestion {
  id: string; author_username?: string; status: string;
  anchor_text?: string | null; proposed_text?: string | null; note?: string | null; created_at?: string;
}

const AVATAR_COLORS = ['#4F46E5', '#0F766E', '#7C3AED', '#B45309', '#BE123C', '#2563EB', '#047857'];
function avatarColor(name: string) { let h = 0; for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0; return AVATAR_COLORS[h % AVATAR_COLORS.length]; }
function initials(name?: string | null) {
  if (!name) return '?';
  const p = name.replace(/[^a-zA-Z0-9]+/g, ' ').trim().split(' ').filter(Boolean);
  return (p.length >= 2 ? p[0][0] + p[1][0] : name.slice(0, 2)).toUpperCase();
}
function Avatar({ name, size = 22 }: { name: string; size?: number }) {
  return <span className="flex shrink-0 items-center justify-center rounded-full font-semibold text-white"
    style={{ background: avatarColor(name), width: size, height: size, fontSize: size * 0.4 }}>{initials(name)}</span>;
}
const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

interface Thread { topId: string; anchor: string; count: number; resolved: boolean; pending: boolean }

export function DocumentReadingSurface({
  slug, docId, md, canComment, canEdit, readOnly, onDocChanged, onAddToChat, revisionNumber, onCommentsChanged,
}: {
  slug: string; docId: string; md: string;
  canComment: boolean; canEdit: boolean; readOnly: boolean;
  onDocChanged: () => void; onAddToChat?: (quote: string) => void;
  /** The version being read — recorded on each new comment so it stays with that version. */
  revisionNumber?: number | null;
  /** Called after this surface changes comments, so other views of them (the Comments rail) refresh. */
  onCommentsChanged?: () => void;
}) {
  const base = `/workspaces/${slug}/documents/${docId}`;
  const { data: commentsRaw, refetch: refetchOwnComments } = useApi<DocComment[]>(`${base}/comments`);
  const refetchComments = useCallback(() => { refetchOwnComments(); onCommentsChanged?.(); },
    [refetchOwnComments, onCommentsChanged]);
  const { data: suggRaw, refetch: refetchSugg } = useApi<Suggestion[]>(`${base}/suggestions?status_filter=pending`);
  const comments = useMemo(() => (Array.isArray(commentsRaw) ? commentsRaw : []), [commentsRaw]);
  const suggestions = useMemo(() => (Array.isArray(suggRaw) ? suggRaw : []).filter((s) => s.status === 'pending'), [suggRaw]);

  const bodyRef = useRef<HTMLDivElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const [menu, setMenu] = useState<{ top: number; left: number; quote: string; target: Element | null } | null>(null);
  // The line under the pointer (gets the gutter comment button) …
  const [hover, setHover] = useState<{ el: HTMLElement; top: number; height: number } | null>(null);
  // … and the comment box that is open under a line: a host element placed right after the line's
  // block, which the box is rendered into (a portal), so it sits in the flow of the document.
  const [box, setBox] = useState<{ host: HTMLElement; quote: string } | null>(null);
  const boxRef = useRef<{ host: HTMLElement; quote: string } | null>(null);
  // … and the thread opened from a highlight: also in the flow, in its own host right after the line.
  // `blockHash`: the visual block the thread was opened on, to tell whether its comment predates the block's current version.
  const [thread, setThread] = useState<{ topId: string; host: HTMLElement; blockHash?: string } | null>(null);
  const threadRef = useRef<{ topId: string; host: HTMLElement } | null>(null);

  // Threads = top-level comments; replies hang off parent_comment_id.
  const repliesOf = (id: string) => comments.filter((c) => c.parent_comment_id === id);
  // Memoised, so the body below is only rebuilt when the comments or suggestions really change —
  // not on every hover or menu state change.
  const threads = useMemo<Thread[]>(() => comments
    .filter((c) => !c.parent_comment_id && c.anchor_text)
    .map((c) => ({ topId: c.id, anchor: c.anchor_text as string, count: 1 + comments.filter((r) => r.parent_comment_id === c.id).length, resolved: !!c.resolved, pending: !!c.pending }))
    .filter((t) => !parseVisualAnchor(t.anchor))           // visual anchors are shown by VisualAnnotations
    .sort((a, b) => b.anchor.length - a.anchor.length), // longer anchors first, so a shorter one can't pre-empt
  [comments]);
  const visualThreads = useMemo<VisualThread[]>(() => comments
    .filter((c) => !c.parent_comment_id && parseVisualAnchor(c.anchor_text))
    .map((c) => ({ topId: c.id, anchor: c.anchor_text as string, resolved: !!c.resolved, pending: !!c.pending })),
  [comments]);

  // Build the body: markdown split into segments, with a suggestion card replacing its anchored line(s).
  const segments = useMemo(() => buildSegments(md, suggestions, threads), [md, suggestions, threads]);

  // Upgrade any ```mermaid placeholders in the rendered body to diagrams (self-heals across re-renders
  // and re-renders on a light/dark toggle).
  useMermaidHydration(bodyRef);
  useVisualBlockHydration(bodyRef);   // ```datamodel / ```mockup / ```excalidraw blocks → their viewers

  const activeTop = thread ? comments.find((c) => c.id === thread.topId) ?? null : null;

  // — selection → menu —
  const onMouseUp = () => {
    if (readOnly || !canComment) return;
    const sel = window.getSelection();
    const root = bodyRef.current;
    if (!sel || sel.rangeCount === 0 || sel.isCollapsed || !root) { setMenu(null); return; }
    const range = sel.getRangeAt(0);
    if (!root.contains(range.commonAncestorContainer)) { setMenu(null); return; }
    const quote = sel.toString().trim();
    if (!quote) { setMenu(null); return; }
    const r = range.getBoundingClientRect();
    // The box opens under the block the selection ends in.
    const end = range.endContainer;
    const target = end.nodeType === 1 ? (end as Element) : end.parentElement;
    closeThread();
    setMenu({ top: r.top - 46, left: r.left + r.width / 2, quote, target });
  };

  // — click an inline highlight → open its thread —
  const onClick = (e: React.MouseEvent) => {
    const mark = (e.target as HTMLElement).closest?.('mark[data-thread]') as HTMLElement | null;
    if (!mark) return;
    openThreadAt(mark, mark.dataset.thread!);
  };
  // Open a thread in the flow, right after the line (or visual block) `target` sits in.
  const openThreadAt = useCallback((target: Element, topId: string) => {
    setMenu(null);
    if (threadRef.current?.topId === topId) return;          // already open under this line
    const root = bodyRef.current;
    const anchor = root ? boxAnchorFor(target, root) : null;
    if (!anchor) return;
    threadRef.current?.host.remove();
    const host = document.createElement(anchor.tagName === 'LI' ? 'li' : 'div');
    host.className = 'doc-line-thread';
    host.style.cssText = 'list-style:none;margin:8px 0 12px;max-width:760px;';
    anchor.after(host);
    threadRef.current = { topId, host };
    setThread({ topId, host, blockHash: (target as HTMLElement).closest<HTMLElement>('[data-block-hash]')?.dataset.blockHash });
  }, []);
  const closeThread = useCallback(() => {
    threadRef.current?.host.remove();
    threadRef.current = null;
    setThread(null);
  }, []);
  useEffect(() => () => { threadRef.current?.host.remove(); }, []);
  useEffect(() => { if (thread && !thread.host.isConnected) closeThread(); }, [segments, thread, closeThread]);

  // — the comment box under a line —
  const closeBox = useCallback(() => {
    boxRef.current?.host.remove();
    boxRef.current = null;
    setBox(null);
  }, []);
  const openBoxAt = useCallback((target: Element | null, quote: string) => {
    const root = bodyRef.current;
    const anchor = root ? boxAnchorFor(target, root) : null;
    if (!anchor || !quote.trim()) return;
    boxRef.current?.host.remove();
    const host = document.createElement(anchor.tagName === 'LI' ? 'li' : 'div');
    host.className = 'doc-line-composer';
    host.style.cssText = 'list-style:none;margin:8px 0;max-width:760px;';
    anchor.after(host);
    boxRef.current = { host, quote };
    setHover(null);
    setMenu(null);
    setBox({ host, quote });
  }, []);
  // Remove the host if the page unmounts while a box is open; and if the document body is redrawn
  // (new comments / a new version) the host goes with it, so drop the box state too.
  useEffect(() => () => { boxRef.current?.host.remove(); }, []);
  useEffect(() => { if (box && !box.host.isConnected) closeBox(); }, [segments, box, closeBox]);

  const addLineComment = async (body: string, attachmentIds: string[] = [], pending = false) => {
    const quote = boxRef.current?.quote;
    if (!quote) return;
    try {
      await apiFetch(`${base}/comments`, {
        method: 'POST',
        body: JSON.stringify({
          body, anchor_text: quote, attachment_ids: attachmentIds, pending,
          ...(revisionNumber != null ? { revision_number: revisionNumber } : {}),
        }),
      });
      window.getSelection()?.removeAllRanges();
      closeBox();
      refetchComments();
      if (!pending) toast.success('Comment added to the document');
    } catch (err: any) { toast.error(err?.message || 'Failed to add comment'); }   // the box stays open with the draft
  };

  // — batch review: the caller's pending drafts (top-level), sent together by "Submit review" —
  const drafts = useMemo(() => comments.filter((c) => c.pending && !c.parent_comment_id), [comments]);
  const submitReview = async (summary: string): Promise<boolean> => {
    try {
      const out = await apiFetch<{ count: number }>(`${base}/comments/submit-review`, {
        method: 'POST',
        body: JSON.stringify({ summary: summary.trim() || null, ...(revisionNumber != null ? { revision_number: revisionNumber } : {}) }),
      });
      refetchComments();
      toast.success(`Review submitted · ${out.count} comment${out.count === 1 ? '' : 's'}`);
      return true;
    } catch (err: any) { toast.error(err?.message || 'Failed to submit the review'); return false; }
  };
  const discardReview = async () => {
    try {
      for (const d of drafts) await apiFetch(`${base}/comments/${d.id}`, { method: 'DELETE' });
      toast('Review discarded');
    } catch (err: any) { toast.error(err?.message || 'Failed to discard the review'); }
    finally { refetchComments(); }
  };

  // — hovering a line → the gutter comment button —
  const onWrapMove = (e: React.MouseEvent) => {
    if (!canComment || readOnly || boxRef.current) return;
    const root = bodyRef.current;
    const wrap = wrapRef.current;
    if (!root || !wrap || !root.contains(e.target as Node)) return;   // over the gutter: keep the button
    const el = commentableBlock(e.target as Element, root);
    if (!el) return;
    setHover((cur) => {
      if (cur?.el === el) return cur;
      return { el, top: el.getBoundingClientRect().top - wrap.getBoundingClientRect().top, height: ownHeight(el) };
    });
  };

  // Resolves true when the reply was posted; false (after saying why) keeps the reply box and its draft.
  const reply = async (parentId: string, anchor: string | null | undefined, body: string): Promise<boolean> => {
    try {
      await apiFetch(`${base}/comments`, { method: 'POST', body: JSON.stringify({ body, parent_comment_id: parentId, anchor_text: anchor ?? null }) });
      refetchComments();
      return true;
    } catch (err: any) { toast.error(err?.message || 'Failed to reply'); return false; }
  };
  const toggleResolve = async (id: string) => {
    try { await apiFetch(`${base}/comments/${id}/resolve`, { method: 'PATCH' }); refetchComments(); }
    catch (err: any) { toast.error(err?.message || 'Failed to update comment'); }
  };
  const decideSuggestion = async (id: string, action: 'accept' | 'reject') => {
    try {
      await apiFetch(`${base}/suggestions/${id}/${action}`, { method: 'POST' });
      refetchSugg();
      if (action === 'accept') { onDocChanged(); toast.success('Change approved — applied to the document'); }
      else toast('Change rejected', { description: 'The document keeps its current wording.' });
    } catch (err: any) { toast.error(err?.message || `Failed to ${action} the change`); }
  };

  return (
    <>
      <CmtStyles />
      {/* The wrapper reaches 40px into the card's left padding: that strip is the gutter the comment
          button lives in, and being inside the wrapper keeps the button while the pointer travels to it. */}
      <div ref={wrapRef} className="relative -ml-10 pl-10" onMouseMove={onWrapMove} onMouseLeave={() => setHover(null)}>
        {hover && canComment && !readOnly && !box && (
          <>
            <div aria-hidden className="pointer-events-none absolute right-0 left-9 rounded-md bg-primary/[0.05]"
              style={{ top: hover.top - 2, height: hover.height + 4 }} />
            <button type="button" aria-label="Comment on this line" title="Comment on this line"
              onClick={() => openBoxAt(hover.el, blockText(hover.el))}
              className="absolute left-1 z-10 grid h-7 w-7 place-items-center rounded-md bg-primary text-primary-foreground shadow-sm outline-none hover:opacity-90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
              style={{ top: hover.top - 2 }}>
              <MessageSquarePlus aria-hidden className="h-3.5 w-3.5" />
            </button>
          </>
        )}
        <div ref={bodyRef} onMouseUp={onMouseUp} onClick={onClick}>
          {segments.map((seg, i) => seg.kind === 'html' ? (
            <HtmlSegment key={i} html={seg.html} />
          ) : (
            <SuggestionCard key={i} s={seg.suggestion} canEdit={canEdit && !readOnly}
              onApprove={() => decideSuggestion(seg.suggestion.id, 'accept')}
              onReject={() => decideSuggestion(seg.suggestion.id, 'reject')} />
          ))}
        </div>
        <VisualAnnotations bodyRef={bodyRef} wrapRef={wrapRef} threads={visualThreads} version={segments}
          canComment={canComment && !readOnly} onComment={openBoxAt} onOpenThread={openThreadAt} />
      </div>

      {/* the comment box, rendered into its host under the line */}
      {box && createPortal(
        <CommentComposer slug={slug} uploadPath={`${base}/attachments`} quote={describeVisualAnchor(box.quote)} onCancel={closeBox}
          onSubmit={(b, ids) => addLineComment(b, ids)}
          onAddToReview={(b, ids) => addLineComment(b, ids, true)} reviewing={drafts.length > 0} />,
        box.host,
      )}

      {/* selection menu */}
      {menu && (
        <>
          <div className="fixed inset-0 z-40" onMouseDown={() => setMenu(null)} />
          <div className="fixed z-50 flex -translate-x-1/2 overflow-hidden rounded-lg border border-border bg-popover shadow-lg"
            style={{ top: menu.top, left: menu.left }} onMouseDown={(e) => e.preventDefault()}>
            <button onClick={() => { openBoxAt(menu.target, menu.quote); window.getSelection()?.removeAllRanges(); }}
              className="flex items-center gap-1.5 px-3 py-2 text-[12.5px] font-medium hover:bg-muted">
              <MessageSquarePlus className="h-3.5 w-3.5 text-primary" /> Add comment
            </button>
            <span className="w-px bg-border" />
            <button onClick={() => { onAddToChat?.(menu.quote); window.getSelection()?.removeAllRanges(); setMenu(null); }}
              className="flex items-center gap-1.5 px-3 py-2 text-[12.5px] font-medium hover:bg-muted">
              <Sparkles className="h-3.5 w-3.5 text-primary" /> Add to chat
            </button>
          </div>
        </>
      )}

      {canComment && !readOnly && drafts.length > 0 && (
        <ReviewBar count={drafts.length} onSubmit={submitReview} onDiscard={discardReview} />
      )}

      {/* thread popover */}
      {thread && activeTop && createPortal(
        <ThreadCard slug={slug} top_comment={activeTop} replies={repliesOf(activeTop.id)}
          canComment={canComment} onClose={closeThread}
          earlierVersion={!!thread.blockHash && parseVisualAnchor(activeTop.anchor_text)?.hash !== undefined
            && parseVisualAnchor(activeTop.anchor_text)!.hash !== thread.blockHash}
          onReply={(body) => reply(activeTop.id, activeTop.anchor_text, body)}
          onToggleResolve={() => toggleResolve(activeTop.id)} />,
        thread.host,
      )}
    </>
  );
}

// One chunk of the rendered document. Memoised on purpose: React 19 re-assigns `innerHTML` whenever a
// component with `dangerouslySetInnerHTML` re-renders, which would throw away the text selection, the
// hovered line and any comment box placed inside the document. With `memo` it only re-renders when the
// HTML itself changes.
const HtmlSegment = memo(function HtmlSegment({ html }: { html: string }) {
  return (
    <div className="prose prose-sm max-w-none dark:prose-invert [&_mark.doc-cmt]:cursor-pointer"
      dangerouslySetInnerHTML={{ __html: html }} />
  );
});

// —— body builder ——————————————————————————————————————————————————————————
type Segment = { kind: 'html'; html: string } | { kind: 'suggestion'; suggestion: Suggestion };

// Inject stable ids + data-outline onto rendered headings (shared slug with the outline rail).
function injectHeadingIds(html: string, used: Set<string>): string {
  return html.replace(/<(h[12])(\s[^>]*)?>([\s\S]*?)<\/\1>/g, (_m, tag, attrs, inner) => {
    const text = String(inner).replace(/<[^>]+>/g, '').trim();
    const id = slugifyHeading(text, used);
    return `<${tag}${attrs || ''} id="${id}" data-outline="${id}">${inner}</${tag}>`;
  });
}

// Wrap a commented span in a highlight. Just the highlight — no inline icon or count badge (the badge
// was noisy); the mark still carries `data-thread`, so clicking the highlighted text opens its thread.
// A multi-line anchor (a selection that spanned several blocks) highlights each of its lines, all
// pointing at the same thread — mirroring the editor's CommentHighlights so both surfaces agree.
function annotate(html: string, threads: Thread[]): string {
  let out = html;
  for (const t of threads) {
    if (!t.anchor) continue;
    const parts = t.anchor.includes('\n')
      ? t.anchor.split('\n').map((s) => s.trim()).filter((s) => s.length >= 2)
      : [t.anchor];
    for (const part of parts) {
      const needle = esc(part);
      const idx = out.indexOf(needle);
      const open = `<mark class="doc-cmt${t.resolved ? ' doc-cmt--resolved' : ''}${t.pending ? ' doc-cmt--pending' : ''}" data-thread="${t.topId}" data-count="${t.count}">`;
      if (idx === -1) {
        // The text may be split by inline formatting (bold, links…): highlight each piece of it.
        const wrapped = markAcrossTags(out, part, open);
        if (wrapped) out = wrapped;
        continue;
      }
      out = out.slice(0, idx) + open + needle + '</mark>' + out.slice(idx + needle.length);
    }
  }
  return out;
}

function buildSegments(md: string, suggestions: Suggestion[], threads: Thread[]): Segment[] {
  const lines = (md || '').split('\n');
  // Map each pending suggestion to the line range of its anchor (exact whole-line match, like the API).
  const placed: { start: number; end: number; suggestion: Suggestion }[] = [];
  for (const s of suggestions) {
    if (!s.anchor_text) continue;
    const needle = s.anchor_text.split('\n');
    for (let i = 0; i + needle.length <= lines.length; i++) {
      if (lines.slice(i, i + needle.length).join('\n') === s.anchor_text) { placed.push({ start: i, end: i + needle.length, suggestion: s }); break; }
    }
  }
  placed.sort((a, b) => a.start - b.start);

  const segs: Segment[] = [];
  let cursor = 0;
  const usedHeadingIds = new Set<string>();
  const flush = (from: number, to: number) => {
    const chunk = lines.slice(from, to).join('\n').trim();
    if (chunk) segs.push({ kind: 'html', html: annotate(injectHeadingIds(renderMarkdown(chunk), usedHeadingIds), threads) });
  };
  for (const p of placed) {
    flush(cursor, p.start);
    segs.push({ kind: 'suggestion', suggestion: p.suggestion });
    cursor = p.end;
  }
  flush(cursor, lines.length);
  if (segs.length === 0) segs.push({ kind: 'html', html: annotate(injectHeadingIds(renderMarkdown(md || ''), new Set()), threads) });
  return segs;
}

// —— inline suggestion (person-authored track change) ————————————————————————
function SuggestionCard({ s, canEdit, onApprove, onReject }: { s: Suggestion; canEdit: boolean; onApprove: () => void; onReject: () => void }) {
  const author = s.author_username || 'someone';
  return (
    <div className="my-3 overflow-hidden rounded-[13px] border border-primary/30 bg-primary/[0.04]">
      <div className="flex items-center gap-2 border-b border-primary/20 px-3.5 py-2.5">
        <Avatar name={author} size={22} />
        <div className="min-w-0 flex-1 leading-tight">
          <span className="text-[12.5px] font-semibold capitalize">{author}</span>
          <span className="text-[12.5px] text-muted-foreground"> suggested a change</span>
          {s.note && <span className="text-[11.5px] text-muted-foreground"> · {s.note}</span>}
        </div>
        {canEdit && (
          <>
            <button onClick={onApprove} className="inline-flex items-center gap-1.5 rounded-md bg-primary px-2.5 py-1.5 text-[12px] font-semibold text-primary-foreground hover:opacity-90">
              <Check className="h-3.5 w-3.5" /> Approve
            </button>
            <button onClick={onReject} className="inline-flex items-center gap-1.5 rounded-md border border-border bg-card px-2.5 py-1.5 text-[12px] font-medium hover:bg-muted">
              <Ban className="h-3.5 w-3.5" /> Reject
            </button>
          </>
        )}
      </div>
      <div className="space-y-1 p-3 font-mono text-[12.5px] leading-[20px]">
        {(s.anchor_text ?? '').split('\n').map((l, i) => (
          <div key={`o${i}`} className="flex gap-2 rounded-md bg-destructive/10 px-2 py-1 text-destructive">
            <span className="select-none opacity-70">−</span><span className="line-through decoration-destructive/60">{l}</span>
          </div>
        ))}
        {(s.proposed_text ?? '').split('\n').map((l, i) => (
          <div key={`n${i}`} className="flex gap-2 rounded-md bg-success/10 px-2 py-1 text-success">
            <span className="select-none opacity-70">+</span><span>{l}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// —— thread ———————————————————————————————————————————————————————————————
function ThreadCard({ slug, top_comment, replies, canComment, onClose, onReply, onToggleResolve, earlierVersion }: {
  slug: string; top_comment: DocComment; replies: DocComment[]; canComment: boolean;
  onClose: () => void; onReply: (b: string) => Promise<boolean>; onToggleResolve: () => void;
  /** A comment on a visual block that has been revised since: say so above the quote. */
  earlierVersion?: boolean;
}) {
  // GitHub-style review thread, in the flow under its line: the messages, then "Reply…" which opens the
  // full comment box. Esc or ✕ closes it.
  const [replying, setReplying] = useState(false);
  const all = [top_comment, ...replies];
  return (
    <div role="region" aria-label="Comment thread" data-inline-thread={top_comment.id}
      className="w-full overflow-hidden rounded-xl border border-border bg-card shadow-sm"
      onMouseDown={(e) => e.stopPropagation()} onMouseUp={(e) => e.stopPropagation()} onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) { e.stopPropagation(); onClose(); } }}>
      <div className="flex items-center gap-2 border-b border-border bg-muted/40 px-3 py-2">
        <MessageSquare className="h-3.5 w-3.5 text-muted-foreground" />
        <span className="flex-1 text-[12px] font-semibold">{all.length} comment{all.length === 1 ? '' : 's'}
          {top_comment.pending && (
            <span title="Only you can see this until you submit your review"
              className="ml-2 rounded-full border border-dashed border-primary/60 px-1.5 py-px text-[10.5px] font-medium text-primary">Pending</span>
          )}
        </span>
        {canComment && !top_comment.pending && <button onClick={onToggleResolve} className="text-[11.5px] font-medium text-muted-foreground hover:text-foreground">{top_comment.resolved ? 'Reopen' : 'Resolve conversation'}</button>}
        <button onClick={onClose} aria-label="Close thread" title="Close (Esc)" className="text-muted-foreground hover:text-foreground"><X className="h-3.5 w-3.5" /></button>
      </div>
      <div className="space-y-3 p-3">
        {earlierVersion && (
          <div data-earlier-version className="flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
            <History aria-hidden className="h-3.5 w-3.5" /> Made on an earlier version — this has been revised since.
          </div>
        )}
        {top_comment.anchor_text && <div className="rounded-md border-l-2 border-warning bg-warning/10 px-2 py-1 text-[11.5px] italic text-muted-foreground line-clamp-2">“{describeVisualAnchor(top_comment.anchor_text)}”</div>}
        {all.map((c) => (
          <div key={c.id} className="flex gap-2">
            <Avatar name={c.author_username || '?'} size={22} />
            <div className="min-w-0 flex-1">
              <div className="flex items-baseline gap-1.5">
                <span className="text-[12px] font-semibold capitalize">{c.author_username || 'Someone'}</span>
                {c.created_at && <span className="text-[11px] text-muted-foreground">{when(c.created_at).rel}</span>}
              </div>
              <p className="mt-0.5 whitespace-pre-wrap text-[12.5px] leading-[18px]">{c.body}</p>
              <CommentFiles attachments={c.attachments} />
            </div>
          </div>
        ))}
      </div>
      {canComment && (
        <div className="border-t border-border bg-muted/20 p-2.5">
          {replying ? (
            <CommentComposer slug={slug} placeholder="Reply… @ to mention" submitLabel="Reply"
              onCancel={() => setReplying(false)}
              onSubmit={async (body) => { if (await onReply(body)) setReplying(false); }} />
          ) : (
            <button type="button" onClick={() => setReplying(true)}
              className="flex w-full items-center gap-2 rounded-md border border-border bg-background px-2.5 py-1.5 text-left text-[12.5px] text-muted-foreground hover:border-primary/50 hover:text-foreground">
              <CornerDownRight className="h-3.5 w-3.5" /> Reply…
            </button>
          )}
        </div>
      )}
    </div>
  );
}

// —— batch review bar ————————————————————————————————————————————————————————
// Sticks to the bottom of the document while the reader has drafts: how many, then "Submit review"
// (with an optional overall summary) or discard them all. Drafts stay private until submitted.
function ReviewBar({ count, onSubmit, onDiscard }: {
  count: number; onSubmit: (summary: string) => Promise<boolean>; onDiscard: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [summary, setSummary] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const submit = async () => {
    setBusy(true);
    try { if (await onSubmit(summary)) { setOpen(false); setSummary(''); } } finally { setBusy(false); }
  };
  return (
    <div role="region" aria-label="Your review"
      className="sticky bottom-3 z-30 mt-6 rounded-xl border border-primary/40 bg-card/95 p-3 shadow-lg backdrop-blur">
      <div className="flex flex-wrap items-center gap-2">
        <ListChecks aria-hidden className="h-4 w-4 text-primary" />
        <span className="text-[13px] font-semibold">Your review</span>
        <span className="text-[12.5px] text-muted-foreground">
          {count} pending comment{count === 1 ? '' : 's'} · only you can see {count === 1 ? 'it' : 'them'} until you submit
        </span>
        <div className="ml-auto flex gap-2">
          {confirmDiscard ? (
            <>
              <span className="self-center text-[12px] text-muted-foreground">Delete all {count}?</span>
              <button type="button" onClick={() => setConfirmDiscard(false)}
                className="rounded-md border border-border bg-card px-3 py-1.5 text-[12.5px] font-medium hover:bg-muted">Keep</button>
              <button type="button" onClick={async () => { setBusy(true); try { await onDiscard(); } finally { setBusy(false); setConfirmDiscard(false); } }}
                disabled={busy}
                className="rounded-md bg-destructive px-3 py-1.5 text-[12.5px] font-semibold text-destructive-foreground hover:opacity-90 disabled:opacity-50">Discard</button>
            </>
          ) : (
            <>
              <button type="button" onClick={() => setConfirmDiscard(true)} disabled={busy}
                className="rounded-md border border-border bg-card px-3 py-1.5 text-[12.5px] font-medium hover:bg-muted disabled:opacity-50">Discard</button>
              {!open && (
                <button type="button" onClick={() => setOpen(true)}
                  className="rounded-md bg-primary px-3 py-1.5 text-[12.5px] font-semibold text-primary-foreground hover:opacity-90">Finish review</button>
              )}
            </>
          )}
        </div>
      </div>
      {open && (
        <div className="mt-3 space-y-2">
          <textarea autoFocus rows={3} value={summary} onChange={(e) => setSummary(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void submit(); }
              else if (e.key === 'Escape') { e.preventDefault(); setOpen(false); }
            }}
            placeholder="Overall summary (optional) — e.g. the direction you want the next revision to take"
            aria-label="Review summary"
            className="w-full resize-y rounded-md border border-border bg-background px-2.5 py-2 text-[13px] outline-none focus-visible:ring-2 focus-visible:ring-ring" />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setOpen(false)}
              className="rounded-md border border-border bg-card px-3 py-1.5 text-[12.5px] font-medium hover:bg-muted">Cancel</button>
            <button type="button" onClick={() => void submit()} disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-[12.5px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50">
              {busy && <Loader2 aria-hidden className="h-3 w-3 animate-spin" />} Submit review
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function CmtStyles() {
  return (
    <style>{`
      mark.doc-cmt { background: hsl(var(--warning) / 0.24); border-radius: 4px; padding: 0 1px; cursor: pointer;
        -webkit-box-decoration-break: clone; box-decoration-break: clone; transition: background .12s ease; }
      mark.doc-cmt:hover { background: hsl(var(--warning) / 0.4); }
      mark.doc-cmt--resolved { background: hsl(var(--muted)); color: hsl(var(--muted-foreground)); }
      mark.doc-cmt--pending { background: hsl(var(--primary) / 0.1); outline: 1.5px dashed hsl(var(--primary) / 0.55); outline-offset: 1px; }
      mark.doc-cmt--pending:hover { background: hsl(var(--primary) / 0.18); }
      /* To-do lists: the tick box is the marker, so no bullet in front of it. */
      .contains-task-list { list-style: none; padding-left: 0.2rem; }
      .contains-task-list .task-list-item { list-style: none; }
      .contains-task-list .task-list-item-checkbox { margin: 0 0.45rem 0 0; vertical-align: -1px; }
    `}</style>
  );
}
