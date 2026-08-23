'use client';

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Check, Loader2, Plus, SmilePlus, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { relativeTime as when } from '@/lib/relative-time';
import { MentionTextarea } from '@/components/mention-textarea';
import { MarkdownText } from '@/components/markdown-text';
import { toast } from 'sonner';

// GitHub-style line-range review comments (atlas #254), now with threaded replies + emoji reactions
// (atlas #599, collaborative PRD). Renders the current revision's content with a line-number gutter;
// click a line's "+" (or click/drag across rows) to select a span, then leave a comment anchored to
// (document, revision, line_start–line_end) + the verbatim span text so it re-anchors across later
// revisions. Each top-level comment renders as a thread: its replies nest beneath it, anyone can react
// with an emoji, and a resolve toggle stays on the root. A `readOnly` variant shows threads without any
// add/reply/react/resolve affordances. Reuses the existing doc-comments query + endpoints.

type Reactions = Record<string, { count: number; mine: boolean }>;

type LineComment = {
  id: string;
  body: string;
  author_username: string;
  resolved: boolean;
  line_start: number | null;
  line_end: number | null;
  anchor_text: string | null;
  revision_number: number | null;
  created_at: string;
  // atlas #599 — set when this comment is a reply to another; aggregated {emoji: {count, mine}}.
  parent_comment_id: string | null;
  reactions: Reactions;
};

// Track-changes suggestion (atlas #600): a proposed replacement of an anchored span, pending until a
// human editor accepts (splices it into a new revision) or rejects it.
type Suggestion = {
  id: string;
  author_username: string | null;
  status: 'pending' | 'accepted' | 'rejected';
  line_start: number | null;
  line_end: number | null;
  anchor_text: string | null;
  proposed_text: string;
  note: string | null;
  revision_number: number | null;
  resolved_by_username: string | null;
  applied_revision_number: number | null;
  created_at: string;
};

const QUICK_EMOJIS = ['👍', '👎', '🎉', '❤️', '🚀', '👀', '😄', '🤔'];

// Re-locate a comment's anchor text in the current content by exact line-block match. Returns the
// 1-based span, or null when the quoted text no longer appears (the comment is then "outdated").
function locate(anchor: string | null, lines: string[]): { start: number; end: number } | null {
  if (!anchor) return null;
  const needle = anchor.split('\n');
  for (let i = 0; i + needle.length <= lines.length; i++) {
    let ok = true;
    for (let j = 0; j < needle.length; j++) {
      if (lines[i + j] !== needle[j]) { ok = false; break; }
    }
    if (ok) return { start: i + 1, end: i + needle.length };
  }
  return null;
}

// Reaction chips + an add-reaction picker. Clicking an existing chip toggles your own reaction; the
// "+" opens a small palette of common emojis. Chips you've reacted with are highlighted.
function ReactionBar({
  reactions,
  onReact,
  readOnly,
}: {
  reactions: Reactions;
  onReact: (emoji: string) => void;
  readOnly: boolean;
}) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const chips = Object.entries(reactions || {}).filter(([, v]) => v.count > 0);
  if (readOnly && chips.length === 0) return null;
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1">
      {chips.map(([emoji, v]) => (
        <button
          key={emoji}
          type="button"
          disabled={readOnly}
          onClick={() => onReact(emoji)}
          className={cn(
            'flex items-center gap-1 rounded-full border px-1.5 py-0.5 text-[11px] leading-none',
            v.mine ? 'border-primary bg-primary/10 text-foreground' : 'bg-background hover:bg-accent/40',
            readOnly && 'cursor-default hover:bg-background',
          )}
          title={readOnly ? undefined : v.mine ? 'Remove your reaction' : 'React'}
        >
          <span>{emoji}</span>
          <span className="tabular-nums text-muted-foreground">{v.count}</span>
        </button>
      ))}
      {!readOnly && (
        <div className="relative">
          <button
            type="button"
            onClick={() => setPickerOpen((o) => !o)}
            className="flex h-5 items-center gap-0.5 rounded-full border bg-background px-1.5 text-[11px] text-muted-foreground hover:bg-accent/40"
            title="Add reaction"
            aria-label="Add reaction"
          >
            <SmilePlus className="h-3 w-3" />
          </button>
          {pickerOpen && (
            <>
              {/* click-away closes the palette */}
              <div className="fixed inset-0 z-10" onClick={() => setPickerOpen(false)} />
              <div className="absolute left-0 z-20 mt-1 flex gap-0.5 rounded-md border bg-popover p-1 shadow-md">
                {QUICK_EMOJIS.map((e) => (
                  <button
                    key={e}
                    type="button"
                    className="rounded px-1 py-0.5 text-sm hover:bg-accent"
                    onClick={() => { onReact(e); setPickerOpen(false); }}
                  >
                    {e}
                  </button>
                ))}
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}

// A single comment card: header meta (author, placement, resolve toggle), body, reactions, its
// nested replies, and a reply composer. Used for both line-anchored and outdated threads.
function CommentCard({
  c,
  childrenOf,
  depth = 0,
  meta,
  snapshot,
  readOnly,
  owner,
  repo,
  slug,
  onReact,
  onReply,
  onToggleResolve,
}: {
  c: LineComment;
  childrenOf: (id: string) => LineComment[];   // recursive nesting (Reddit-style, atlas #599)
  depth?: number;
  meta: ReactNode;         // descriptor spans shown after the author name
  snapshot?: string | null; // verbatim outdated snapshot to show above the body, if any
  readOnly: boolean;
  owner?: string;
  repo?: string;
  slug?: string;           // repo-less workspace spec → workspace-scoped @mention typeahead
  onReact: (commentId: string, emoji: string) => void;
  onReply: (parentId: string, body: string) => Promise<void>;
  onToggleResolve: (id: string) => void;
}) {
  const [replyOpen, setReplyOpen] = useState(false);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const replies = childrenOf(c.id);

  const submit = async () => {
    if (!draft.trim() || busy) return;
    setBusy(true);
    try {
      await onReply(c.id, draft.trim());
      setDraft('');
      setReplyOpen(false);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={cn('rounded border bg-background p-2', c.resolved && 'opacity-60')}>
      <div className="mb-0.5 flex items-center gap-2 text-[11px] text-muted-foreground">
        <span className="font-medium text-foreground">{c.author_username}</span>
        {meta}
        {c.created_at && <span title={when(c.created_at).abs}>· {when(c.created_at).rel}</span>}
        {c.resolved && <span className="text-green-600 dark:text-green-500">resolved</span>}
        {!readOnly && (
          <button type="button" className="ml-auto hover:text-foreground" onClick={() => onToggleResolve(c.id)}>
            {c.resolved ? 'Reopen' : 'Resolve'}
          </button>
        )}
      </div>
      {snapshot && (
        <pre className="mb-1 overflow-x-auto whitespace-pre-wrap rounded bg-muted px-2 py-1 text-[11px] text-muted-foreground">{snapshot}</pre>
      )}
      <MarkdownText content={c.body} className="text-sm" />
      <ReactionBar reactions={c.reactions} onReact={(e) => onReact(c.id, e)} readOnly={readOnly} />

      {/* Nested replies — recurse so replies-to-replies nest (Reddit-style, arbitrary depth). */}
      {replies.length > 0 && (
        <div className="mt-2 space-y-2 border-l-2 border-muted pl-2">
          {replies.map((r) => (
            <CommentCard
              key={r.id}
              c={r}
              childrenOf={childrenOf}
              depth={depth + 1}
              meta={null}
              readOnly={readOnly}
              owner={owner}
              repo={repo}
              slug={slug}
              onReact={onReact}
              onReply={onReply}
              onToggleResolve={onToggleResolve}
            />
          ))}
        </div>
      )}

      {/* Reply composer */}
      {!readOnly && (
        replyOpen ? (
          <div className="mt-2">
            <MentionTextarea
              owner={owner}
              repo={repo}
              slug={slug}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              rows={2}
              autoFocus
              placeholder={slug && (!owner || !repo) ? 'Reply… @ people' : 'Reply… @ people, issues, docs · # issues'}
              className="text-sm"
            />
            <div className="mt-1 flex justify-end gap-2">
              <Button variant="ghost" size="sm" onClick={() => { setReplyOpen(false); setDraft(''); }}>Cancel</Button>
              <Button size="sm" onClick={submit} disabled={busy || !draft.trim()}>
                {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Reply'}
              </Button>
            </div>
          </div>
        ) : (
          <button
            type="button"
            className="mt-1 text-[11px] text-muted-foreground hover:text-foreground"
            onClick={() => setReplyOpen(true)}
          >
            Reply
          </button>
        )
      )}
    </div>
  );
}

export function LineCommentsView({
  owner,
  repo,
  slug,
  docId,
  content,
  revisionNumber,
  readOnly = false,
}: {
  owner?: string;
  repo?: string;
  // Repo-less workspace spec: comments go through /workspaces/{slug}/documents/{id}/comments (same
  // line-anchor contract). Suggestions (track-changes) have no workspace route yet, so they're off.
  slug?: string;
  docId: string;
  content: string;
  revisionNumber: number;
  // Read-only: render existing annotation threads but no "+", composer, or resolve toggle — adding
  // happens in the Builder. Used by the read-only doc page.
  readOnly?: boolean;
}) {
  const qc = useQueryClient();
  const wsMode = !!slug && (!owner || !repo);
  const base = wsMode ? `/workspaces/${slug}/documents/${docId}` : `/repos/${owner}/${repo}/documents/${docId}`;
  const cKey = wsMode ? ['ws-doc', slug, docId, 'comments'] : queryKeys.docs.comments(owner!, repo!, docId);
  const sKey = wsMode ? ['ws-doc', slug, docId, 'suggestions'] : queryKeys.docs.suggestions(owner!, repo!, docId);
  const { data: comments } = useApiQuery<LineComment[]>(cKey, `${base}/comments`);
  const { data: suggestions } = useApiQuery<Suggestion[]>(sKey, `${base}/suggestions`);
  const lines = useMemo(() => content.split('\n'), [content]);

  // Group replies under their parent so top-level threads can render them nested (atlas #599).
  const repliesByParent = useMemo(() => {
    const m = new Map<string, LineComment[]>();
    for (const c of comments || []) {
      if (!c.parent_comment_id) continue;
      const arr = m.get(c.parent_comment_id) ?? [];
      arr.push(c);
      m.set(c.parent_comment_id, arr);
    }
    return m;
  }, [comments]);

  // Resolve every top-level line-anchored comment against the CURRENT content. A comment on the
  // revision being viewed trusts its stored line numbers; one from an older revision is re-located by
  // matching its anchor text (line numbers drift). Anything we can't place is "outdated" — surfaced
  // separately (with its original snapshot) rather than mis-rendered on unrelated lines or dropped.
  // Replies (parent_comment_id set) are never placed here — they render under their parent.
  type Placed = LineComment & { at: { start: number; end: number }; moved: boolean };
  const { byLine, outdated } = useMemo(() => {
    const m = new Map<number, Placed[]>();
    const out: LineComment[] = [];
    for (const c of comments || []) {
      if (c.parent_comment_id) continue; // replies nest under their parent, not on a line
      if (c.line_start == null || c.line_end == null) continue;
      let at: { start: number; end: number } | null = null;
      let moved = false;
      if (c.revision_number === revisionNumber && c.line_end <= lines.length) {
        at = { start: c.line_start, end: c.line_end }; // same revision — stored lines are valid
      } else {
        at = locate(c.anchor_text, lines); // drifted — re-anchor by the quoted text
        moved = at != null;
      }
      if (at) {
        const arr = m.get(at.end) ?? [];
        arr.push({ ...c, at, moved });
        m.set(at.end, arr);
      } else {
        out.push(c);
      }
    }
    return { byLine: m, outdated: out };
  }, [comments, lines, revisionNumber]);

  const [sel, setSel] = useState<{ start: number; end: number } | null>(null);
  const dragging = useRef(false);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  // Composer can either add a comment or propose a track-changes edit to the selected span (#600).
  const [mode, setMode] = useState<'comment' | 'suggest'>('comment');
  const [proposed, setProposed] = useState('');
  const [note, setNote] = useState('');

  const norm = (x: { start: number; end: number }) => ({ start: Math.min(x.start, x.end), end: Math.max(x.start, x.end) });
  const s = sel ? norm(sel) : null;
  const inSel = (ln: number) => !!s && ln >= s.start && ln <= s.end;
  const spanText = s ? lines.slice(s.start - 1, s.end).join('\n') : '';

  // Entering suggest mode (or moving the selection) seeds the editor with the current span text so the
  // reviewer edits it in place.
  useEffect(() => {
    if (mode === 'suggest') setProposed(spanText);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, s?.start, s?.end]);

  const invalidate = () => qc.invalidateQueries({ queryKey: cKey });
  const invalidateSuggestions = () => qc.invalidateQueries({ queryKey: sKey });

  const submit = async () => {
    if (!s || !draft.trim() || busy) return;
    setBusy(true);
    try {
      // Capture the verbatim text of the selected span as the durable anchor, so the comment can be
      // re-located after later revisions shift line numbers.
      const anchorText = lines.slice(s.start - 1, s.end).join('\n');
      await apiFetch(`${base}/comments`, {
        method: 'POST',
        body: JSON.stringify({
          body: draft.trim(), line_start: s.start, line_end: s.end,
          anchor_text: anchorText, revision_number: revisionNumber,
        }),
      });
      setDraft('');
      setSel(null);
      invalidate();
      toast.success(`Commented on lines ${s.start}–${s.end}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to add comment');
    } finally {
      setBusy(false);
    }
  };

  const toggleResolve = async (id: string) => {
    try {
      await apiFetch(`${base}/comments/${id}/resolve`, { method: 'PATCH' });
      invalidate();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to update comment');
    }
  };

  const react = async (commentId: string, emoji: string) => {
    try {
      await apiFetch(`${base}/comments/${commentId}/reactions`, {
        method: 'POST', body: JSON.stringify({ emoji }),
      });
      invalidate();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to react');
    }
  };

  const reply = async (parentId: string, body: string) => {
    try {
      await apiFetch(`${base}/comments`, {
        method: 'POST', body: JSON.stringify({ body, parent_comment_id: parentId }),
      });
      invalidate();
      toast.success('Reply added');
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to reply');
      throw e; // keep the composer open on failure
    }
  };

  const closeComposer = () => { setSel(null); setDraft(''); setProposed(''); setNote(''); setMode('comment'); };

  const submitSuggestion = async () => {
    if (!s || busy || proposed === spanText) return; // no-op if unchanged
    setBusy(true);
    try {
      await apiFetch(`${base}/suggestions`, {
        method: 'POST',
        body: JSON.stringify({
          line_start: s.start, line_end: s.end, anchor_text: spanText,
          proposed_text: proposed, note: note.trim() || null, revision_number: revisionNumber,
        }),
      });
      closeComposer();
      invalidateSuggestions();
      toast.success(`Suggested an edit to lines ${s.start}–${s.end}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to suggest edit');
    } finally {
      setBusy(false);
    }
  };

  const resolveSuggestion = async (id: string, action: 'accept' | 'reject') => {
    try {
      await apiFetch(`${base}/suggestions/${id}/${action}`, { method: 'POST' });
      invalidateSuggestions();
      if (action === 'accept') {
        // Accepting splices a new revision — refresh the doc content + comment anchors.
        if (!wsMode) qc.invalidateQueries({ queryKey: queryKeys.docs.detail(owner!, repo!, docId) });
        invalidate();
        toast.success('Suggestion applied');
      } else {
        toast.success('Suggestion rejected');
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : `Failed to ${action} suggestion`);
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
        {readOnly ? (
          `Comments on v${revisionNumber} — annotate in the Builder to add.`
        ) : (
          <>Reviewing v{revisionNumber} — click the <Plus className="inline h-3 w-3 align-text-bottom" /> on a line (or drag across lines) to comment.</>
        )}
      </div>

      {lines.map((text, i) => {
        const ln = i + 1;
        const threads = byLine.get(ln) || [];
        return (
          <div key={ln}>
            {/* The whole row (gutter + text) is the select target when editable, so clicking/dragging
                anywhere — not just the narrow gutter — opens the composer (atlas #254). */}
            <div
              className={cn('flex items-start',
                !readOnly && 'group cursor-pointer select-none',
                inSel(ln) ? 'bg-primary/10' : (!readOnly && 'hover:bg-accent/30'))}
              onMouseDown={readOnly ? undefined : (e) => { e.preventDefault(); dragging.current = true; setSel({ start: ln, end: ln }); }}
              onMouseEnter={readOnly ? undefined : () => { if (dragging.current) setSel((p) => (p ? { ...p, end: ln } : { start: ln, end: ln })); }}
              title={readOnly ? undefined : 'Click a line or drag across lines to comment'}
            >
              <div className="flex w-16 shrink-0 items-center gap-1 border-r py-0.5 pr-1.5">
                {/* GitHub-style "+" — persistent (subtle), brightens on hover; opens the composer here. */}
                {!readOnly && (
                  <button
                    type="button"
                    onMouseDown={(e) => { e.stopPropagation(); e.preventDefault(); dragging.current = true; setSel({ start: ln, end: ln }); }}
                    className="flex h-4 w-4 shrink-0 items-center justify-center rounded bg-primary text-primary-foreground opacity-40 transition-opacity hover:opacity-100 group-hover:opacity-100"
                    title="Comment on this line"
                    aria-label={`Comment on line ${ln}`}
                  >
                    <Plus className="h-3 w-3" />
                  </button>
                )}
                <span className="flex-1 py-0.5 pr-1 text-right text-muted-foreground">{ln}</span>
              </div>
              <pre className="flex-1 overflow-x-auto whitespace-pre-wrap px-3 py-0.5">{text || ' '}</pre>
            </div>

            {/* Composer, anchored just after the end of the current selection. Two modes: leave a
                comment, or propose a track-changes edit to the selected span (#600). */}
            {!readOnly && s && s.end === ln && (
              <div className="border-y bg-muted/20 p-2 font-sans">
                <div className="mb-1.5 flex items-center gap-1">
                  {(['comment', 'suggest'] as const).map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setMode(m)}
                      className={cn('rounded px-2 py-0.5 text-[11px]',
                        mode === m ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-accent/40')}
                    >
                      {m === 'comment' ? 'Comment' : 'Suggest edit'}
                    </button>
                  ))}
                  <span className="ml-auto text-[11px] text-muted-foreground">
                    lines {s.start}{s.end !== s.start ? `–${s.end}` : ''}
                  </span>
                </div>

                {mode === 'comment' ? (
                  <>
                    <MentionTextarea
                      owner={owner}
                      repo={repo}
                      slug={slug}
                      value={draft}
                      onChange={(e) => setDraft(e.target.value)}
                      rows={2}
                      autoFocus
                      placeholder={wsMode ? 'Leave a comment… @ people' : 'Leave a comment… @ people, issues, docs · # issues'}
                      className="text-sm"
                    />
                    <div className="mt-1.5 flex justify-end gap-2">
                      <Button variant="ghost" size="sm" onClick={closeComposer}>Cancel</Button>
                      <Button size="sm" onClick={submit} disabled={busy || !draft.trim()}>
                        {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Comment'}
                      </Button>
                    </div>
                  </>
                ) : (
                  <>
                    <div className="mb-1 text-[11px] text-muted-foreground">Edit the selected text — your change is proposed for a human editor to accept.</div>
                    <textarea
                      value={proposed}
                      onChange={(e) => setProposed(e.target.value)}
                      rows={Math.min(8, Math.max(2, proposed.split('\n').length))}
                      autoFocus
                      spellCheck={false}
                      className="w-full rounded border bg-background px-2 py-1 font-mono text-sm"
                    />
                    <input
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      placeholder="Add a note (optional)"
                      className="mt-1.5 w-full rounded border bg-background px-2 py-1 text-sm"
                    />
                    <div className="mt-1.5 flex justify-end gap-2">
                      <Button variant="ghost" size="sm" onClick={closeComposer}>Cancel</Button>
                      <Button size="sm" onClick={submitSuggestion} disabled={busy || proposed === spanText}>
                        {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Suggest edit'}
                      </Button>
                    </div>
                  </>
                )}
              </div>
            )}

            {/* Existing threads anchored to this line */}
            {threads.length > 0 && (
              <div className="space-y-2 border-y bg-muted/10 px-3 py-2 font-sans">
                {threads.map((c) => (
                  <CommentCard
                    key={c.id}
                    c={c}
                    childrenOf={(id) => repliesByParent.get(id) || []}
                    readOnly={readOnly}
                    owner={owner}
                    repo={repo}
                    slug={slug}
                    onReact={react}
                    onReply={reply}
                    onToggleResolve={toggleResolve}
                    meta={
                      <>
                        <span>lines {c.at.start}{c.at.end !== c.at.start ? `–${c.at.end}` : ''}</span>
                        {c.moved && (
                          <span
                            className="rounded bg-amber-100 px-1 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200"
                            title={`Re-anchored to the current text — originally lines ${c.line_start}–${c.line_end} of v${c.revision_number}`}
                          >
                            re-anchored
                          </span>
                        )}
                      </>
                    }
                  />
                ))}
              </div>
            )}
          </div>
        );
      })}

      {/* Outdated: comments whose anchored text no longer appears in the current content. Shown with
          their original snapshot so they're never mis-placed on unrelated lines or silently lost. */}
      {outdated.length > 0 && (
        <div className="border-t bg-amber-50/40 p-3 font-sans dark:bg-amber-950/20">
          <div className="mb-2 text-[11px] font-medium uppercase tracking-wide text-amber-800 dark:text-amber-200">
            Outdated ({outdated.length}) — the text these referred to has changed
          </div>
          <div className="space-y-2">
            {outdated.map((c) => (
              <CommentCard
                key={c.id}
                c={c}
                childrenOf={(id) => repliesByParent.get(id) || []}
                snapshot={c.anchor_text}
                readOnly={readOnly}
                owner={owner}
                repo={repo}
                slug={slug}
                onReact={react}
                onReply={reply}
                onToggleResolve={toggleResolve}
                meta={<span>orig. lines {c.line_start}{c.line_end !== c.line_start ? `–${c.line_end}` : ''} · v{c.revision_number}</span>}
              />
            ))}
          </div>
        </div>
      )}

      {/* Suggestions (track-changes, #600): proposed edits with original→proposed diff. Pending ones
          get accept/reject in editable mode — accepting is human-gated server-side. */}
      {(suggestions || []).length > 0 && (
        <div className="border-t bg-muted/10 p-3 font-sans">
          {(() => {
            const sorted = [...(suggestions || [])].sort(
              (a, b) => (a.status === 'pending' ? 0 : 1) - (b.status === 'pending' ? 0 : 1));
            const pending = sorted.filter((x) => x.status === 'pending').length;
            return (
              <>
                <div className="mb-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                  Suggestions ({sorted.length}{pending ? `, ${pending} pending` : ''})
                </div>
                <div className="space-y-2">
                  {sorted.map((sg) => (
                    <div
                      key={sg.id}
                      className={cn('rounded border bg-background p-2', sg.status !== 'pending' && 'opacity-70')}
                    >
                      <div className="mb-1 flex items-center gap-2 text-[11px] text-muted-foreground">
                        <span className="font-medium text-foreground">{sg.author_username || 'someone'}</span>
                        <span>proposes an edit</span>
                        {sg.line_start != null && (
                          <span>· lines {sg.line_start}{sg.line_end !== sg.line_start ? `–${sg.line_end}` : ''}</span>
                        )}
                        {sg.created_at && <span title={when(sg.created_at).abs}>· {when(sg.created_at).rel}</span>}
                        <span
                          className={cn('rounded px-1',
                            sg.status === 'pending' && 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200',
                            sg.status === 'accepted' && 'bg-green-100 text-green-800 dark:bg-green-950/50 dark:text-green-300',
                            sg.status === 'rejected' && 'bg-muted text-muted-foreground')}
                        >
                          {sg.status}{sg.status === 'accepted' && sg.applied_revision_number ? ` · v${sg.applied_revision_number}` : ''}
                        </span>
                        {sg.status !== 'pending' && sg.resolved_by_username && <span>by {sg.resolved_by_username}</span>}
                        {!readOnly && sg.status === 'pending' && (
                          <div className="ml-auto flex gap-1">
                            <button
                              type="button"
                              onClick={() => resolveSuggestion(sg.id, 'accept')}
                              className="flex items-center gap-1 rounded border border-green-600/40 px-1.5 py-0.5 text-green-700 hover:bg-green-50 dark:text-green-400 dark:hover:bg-green-950/40"
                              title="Accept — apply this edit as a new revision"
                            >
                              <Check className="h-3 w-3" /> Accept
                            </button>
                            <button
                              type="button"
                              onClick={() => resolveSuggestion(sg.id, 'reject')}
                              className="flex items-center gap-1 rounded border px-1.5 py-0.5 hover:bg-accent/40"
                              title="Reject — discard this suggestion"
                            >
                              <X className="h-3 w-3" /> Reject
                            </button>
                          </div>
                        )}
                      </div>
                      {/* original → proposed diff */}
                      <pre className="overflow-x-auto whitespace-pre-wrap rounded bg-red-50 px-2 py-1 font-mono text-[11px] text-red-900 line-through dark:bg-red-950/30 dark:text-red-200/80">{sg.anchor_text || '(no original captured)'}</pre>
                      <pre className="mt-0.5 overflow-x-auto whitespace-pre-wrap rounded bg-green-50 px-2 py-1 font-mono text-[11px] text-green-900 dark:bg-green-950/30 dark:text-green-200">{sg.proposed_text || '(deletion)'}</pre>
                      {sg.note && <div className="mt-1 text-[11px] text-muted-foreground">{sg.note}</div>}
                    </div>
                  ))}
                </div>
              </>
            );
          })()}
        </div>
      )}
    </div>
  );
}
