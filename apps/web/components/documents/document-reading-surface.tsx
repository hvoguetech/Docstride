'use client';

/**
 * DocumentReadingSurface — the document body with its collaboration rendered ON the document:
 *
 *   • anchored comments appear as inline highlights (with a count badge) exactly where they were
 *     made; clicking one opens its thread (replies + resolve) right there;
 *   • selecting any text pops a small menu — "Add comment" (opens a composer whose comment is
 *     anchored to the selection) or "Add to chat";
 *   • a pending track-changes suggestion (POST …/suggestions) renders inline as an Approve / Reject
 *     diff card in place of the line it edits — the same card an AI edit uses, attributed to its
 *     author (e.g. Bob). Approve calls the human-gated accept endpoint (splices a new revision).
 *
 * All writes hit the existing workspace document APIs (comments / suggestions); after each we refetch.
 * The markdown is split into segments so a suggestion card can sit exactly at its anchored line.
 */

import { useMemo, useRef, useState } from 'react';
import { useApi, apiFetch } from '@/lib/use-api';
import { renderMarkdown } from '@/lib/render-markdown';
import { useMermaidHydration } from './use-mermaid-hydration';
import { useVisualBlockHydration } from './use-visual-block-hydration';
import { MentionTextarea } from '@/components/mention-textarea';
import { cn } from '@/lib/utils';
import { toast } from 'sonner';
import { relativeTime as when } from '@/lib/relative-time';
import { slugifyHeading } from '@/components/documents/doc-outline-rail';
import { MessageSquare, MessageSquarePlus, Sparkles, X, Check, Ban, CornerDownRight, Loader2 } from 'lucide-react';

interface DocComment {
  id: string; parent_comment_id: string | null; body: string;
  author_username?: string; resolved?: boolean; anchor_text?: string | null; created_at?: string;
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

interface Thread { topId: string; anchor: string; count: number; resolved: boolean }

export function DocumentReadingSurface({
  slug, docId, md, canComment, canEdit, readOnly, onDocChanged, onAddToChat,
}: {
  slug: string; docId: string; md: string;
  canComment: boolean; canEdit: boolean; readOnly: boolean;
  onDocChanged: () => void; onAddToChat?: (quote: string) => void;
}) {
  const base = `/workspaces/${slug}/documents/${docId}`;
  const { data: commentsRaw, refetch: refetchComments } = useApi<DocComment[]>(`${base}/comments`);
  const { data: suggRaw, refetch: refetchSugg } = useApi<Suggestion[]>(`${base}/suggestions?status_filter=pending`);
  const comments = useMemo(() => (Array.isArray(commentsRaw) ? commentsRaw : []), [commentsRaw]);
  const suggestions = useMemo(() => (Array.isArray(suggRaw) ? suggRaw : []).filter((s) => s.status === 'pending'), [suggRaw]);

  const bodyRef = useRef<HTMLDivElement>(null);
  const [menu, setMenu] = useState<{ top: number; left: number; quote: string } | null>(null);
  const [composer, setComposer] = useState<{ top: number; left: number; quote: string } | null>(null);
  const [thread, setThread] = useState<{ topId: string; top: number; left: number } | null>(null);

  // Threads = top-level comments; replies hang off parent_comment_id.
  const topLevel = comments.filter((c) => !c.parent_comment_id);
  const repliesOf = (id: string) => comments.filter((c) => c.parent_comment_id === id);
  const threads: Thread[] = topLevel
    .filter((c) => c.anchor_text)
    .map((c) => ({ topId: c.id, anchor: c.anchor_text as string, count: 1 + repliesOf(c.id).length, resolved: !!c.resolved }))
    .sort((a, b) => b.anchor.length - a.anchor.length); // longer anchors first, so a shorter one can't pre-empt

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
    setThread(null);
    setMenu({ top: r.top - 46, left: r.left + r.width / 2, quote });
  };

  // — click an inline highlight → open its thread —
  const onClick = (e: React.MouseEvent) => {
    const mark = (e.target as HTMLElement).closest?.('mark[data-thread]') as HTMLElement | null;
    if (!mark) return;
    const topId = mark.dataset.thread!;
    const r = mark.getBoundingClientRect();
    setMenu(null);
    setThread({ topId, top: r.bottom + 8, left: Math.min(r.left, window.innerWidth - 360) });
  };

  const addComment = async (body: string, anchor: string) => {
    try {
      await apiFetch(`${base}/comments`, { method: 'POST', body: JSON.stringify({ body, anchor_text: anchor }) });
      window.getSelection()?.removeAllRanges();
      setComposer(null);
      refetchComments();
      toast.success('Comment added to the document');
    } catch (err: any) { toast.error(err?.message || 'Failed to add comment'); }
  };
  const reply = async (parentId: string, anchor: string | null | undefined, body: string) => {
    try {
      await apiFetch(`${base}/comments`, { method: 'POST', body: JSON.stringify({ body, parent_comment_id: parentId, anchor_text: anchor ?? null }) });
      refetchComments();
    } catch (err: any) { toast.error(err?.message || 'Failed to reply'); }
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
      <div ref={bodyRef} onMouseUp={onMouseUp} onClick={onClick}>
        {segments.map((seg, i) => seg.kind === 'html' ? (
          <div key={i} className="prose prose-sm max-w-none dark:prose-invert [&_mark.doc-cmt]:cursor-pointer"
            dangerouslySetInnerHTML={{ __html: seg.html }} />
        ) : (
          <SuggestionCard key={i} s={seg.suggestion} canEdit={canEdit && !readOnly}
            onApprove={() => decideSuggestion(seg.suggestion.id, 'accept')}
            onReject={() => decideSuggestion(seg.suggestion.id, 'reject')} />
        ))}
      </div>

      {/* selection menu */}
      {menu && (
        <>
          <div className="fixed inset-0 z-40" onMouseDown={() => setMenu(null)} />
          <div className="fixed z-50 flex -translate-x-1/2 overflow-hidden rounded-lg border border-border bg-popover shadow-lg"
            style={{ top: menu.top, left: menu.left }} onMouseDown={(e) => e.preventDefault()}>
            <button onClick={() => { setComposer({ ...menu }); setMenu(null); }}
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

      {/* comment composer */}
      {composer && (
        <>
          <div className="fixed inset-0 z-40" onMouseDown={() => { setComposer(null); window.getSelection()?.removeAllRanges(); }} />
          <Composer top={composer.top} left={composer.left} quote={composer.quote} slug={slug}
            onCancel={() => { setComposer(null); window.getSelection()?.removeAllRanges(); }}
            onSubmit={(body) => addComment(body, composer.quote)} />
        </>
      )}

      {/* thread popover */}
      {thread && activeTop && (
        <>
          <div className="fixed inset-0 z-40" onMouseDown={() => setThread(null)} />
          <ThreadCard top={thread.top} left={thread.left} top_comment={activeTop} replies={repliesOf(activeTop.id)}
            canComment={canComment} onClose={() => setThread(null)}
            onReply={(body) => reply(activeTop.id, activeTop.anchor_text, body)}
            onToggleResolve={() => toggleResolve(activeTop.id)} />
        </>
      )}
    </>
  );
}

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
      if (idx === -1) continue;
      const mark = `<mark class="doc-cmt${t.resolved ? ' doc-cmt--resolved' : ''}" data-thread="${t.topId}" data-count="${t.count}">${needle}</mark>`;
      out = out.slice(0, idx) + mark + out.slice(idx + needle.length);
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

// —— composer + thread ————————————————————————————————————————————————————
function Composer({ top, left, quote, slug, onCancel, onSubmit }: { top: number; left: number; quote: string; slug: string; onCancel: () => void; onSubmit: (b: string) => void }) {
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);
  const clampedLeft = Math.min(Math.max(left, 150), (typeof window !== 'undefined' ? window.innerWidth : 1200) - 150);
  const submit = async () => { if (!body.trim() || busy) return; setBusy(true); try { await onSubmit(body.trim()); } finally { setBusy(false); } };
  return (
    <div className="fixed z-50 w-[280px] -translate-x-1/2 rounded-xl border border-border bg-popover p-3 shadow-xl"
      style={{ top: top + 8, left: clampedLeft }} onMouseDown={(e) => e.stopPropagation()}>
      <div className="mb-2 rounded-md border-l-2 border-warning bg-warning/10 px-2 py-1 text-[11.5px] italic text-muted-foreground line-clamp-2">“{quote}”</div>
      {/* @mention people/issues/docs while composing (same typeahead the Comments rail uses). */}
      <MentionTextarea slug={slug} autoFocus rows={3} value={body} onChange={(e) => setBody(e.target.value)} placeholder="Add a comment… @ to mention"
        className="w-full resize-none rounded-md border border-border bg-background px-2.5 py-2 text-[13px] outline-none focus:border-primary"
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) submit(); }} />
      <div className="mt-2 flex justify-end gap-2">
        <button onClick={onCancel} className="rounded-md px-2.5 py-1.5 text-[12px] font-medium text-muted-foreground hover:bg-muted">Cancel</button>
        <button onClick={submit} disabled={!body.trim() || busy}
          className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-[12px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50">
          {busy && <Loader2 className="h-3 w-3 animate-spin" />} Comment
        </button>
      </div>
    </div>
  );
}

function ThreadCard({ top, left, top_comment, replies, canComment, onClose, onReply, onToggleResolve }: {
  top: number; left: number; top_comment: DocComment; replies: DocComment[]; canComment: boolean;
  onClose: () => void; onReply: (b: string) => void; onToggleResolve: () => void;
}) {
  const [reply, setReply] = useState('');
  const all = [top_comment, ...replies];
  const submit = () => { if (reply.trim()) { onReply(reply.trim()); setReply(''); } };
  return (
    <div className="fixed z-50 w-[330px] rounded-xl border border-border bg-popover shadow-xl" style={{ top, left }} onMouseDown={(e) => e.stopPropagation()}>
      <div className="flex items-center gap-2 border-b border-border px-3 py-2">
        <MessageSquare className="h-3.5 w-3.5 text-muted-foreground" />
        <span className="flex-1 text-[12px] font-semibold">{all.length} comment{all.length === 1 ? '' : 's'}</span>
        {canComment && <button onClick={onToggleResolve} className="text-[11.5px] font-medium text-muted-foreground hover:text-foreground">{top_comment.resolved ? 'Reopen' : 'Resolve'}</button>}
        <button onClick={onClose} className="text-muted-foreground hover:text-foreground"><X className="h-3.5 w-3.5" /></button>
      </div>
      <div className="max-h-[280px] space-y-3 overflow-y-auto p-3">
        {top_comment.anchor_text && <div className="rounded-md border-l-2 border-warning bg-warning/10 px-2 py-1 text-[11.5px] italic text-muted-foreground line-clamp-2">“{top_comment.anchor_text}”</div>}
        {all.map((c) => (
          <div key={c.id} className="flex gap-2">
            <Avatar name={c.author_username || '?'} size={22} />
            <div className="min-w-0 flex-1">
              <div className="flex items-baseline gap-1.5">
                <span className="text-[12px] font-semibold capitalize">{c.author_username || 'Someone'}</span>
                {c.created_at && <span className="text-[11px] text-muted-foreground">{when(c.created_at).rel}</span>}
              </div>
              <p className="mt-0.5 whitespace-pre-wrap text-[12.5px] leading-[18px]">{c.body}</p>
            </div>
          </div>
        ))}
      </div>
      {canComment && (
        <div className="flex items-center gap-2 border-t border-border p-2.5">
          <CornerDownRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          <input value={reply} onChange={(e) => setReply(e.target.value)} placeholder="Reply…"
            onKeyDown={(e) => { if (e.key === 'Enter') submit(); }}
            className="min-w-0 flex-1 rounded-md border border-border bg-background px-2.5 py-1.5 text-[12.5px] outline-none focus:border-primary" />
          <button onClick={submit} disabled={!reply.trim()} className="rounded-md bg-primary px-2.5 py-1.5 text-[12px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50">Reply</button>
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
    `}</style>
  );
}
