'use client';

/**
 * DocumentView — the single, canonical document view (the design's "isDoc"). Used for EVERY
 * document open (deep link + any click through the Documents surface). Layout:
 *   breadcrumb header (presence · version · Ask · Share) · the doc body as a card on the canvas ·
 *   a right rail with two tabs — AI chat and Comments (approvers + comment threads).
 *
 * It reuses the existing building blocks rather than reinventing them:
 *   • AI chat        → SpecAgentPane (the repo Spec Agent) for repo-bound specs; repo-less specs get
 *                      an "Open in Ask" entry (no inline workspace agent exists yet).
 *   • Comments tab   → an approvers block (live approval run + human Approve / Request changes) +
 *                      ApprovalJourney (timeline) + SpecParticipantsPanel (reviewers) + interactive
 *                      comment threads (reply / resolve / react + a top-level composer).
 *
 * Everything write-side reuses the endpoints already proven by line-comments-view + approvals/page
 * (no new contracts): comments POST/PATCH/reactions under /workspaces/{slug}/documents/{docId}, and
 * approval-run approve/reject under /workspaces/{slug}/approvals/runs/{id}. Actions are capability-
 * gated off the participants resolver so the UI never offers an action the API would reject.
 */

import { useState } from 'react';
import Link from 'next/link';
import { useApi, apiFetch } from '@/lib/use-api';
import { renderMarkdown } from '@/lib/render-markdown';
import { cn } from '@/lib/utils';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { ApprovalJourney } from '@/components/approvals/approval-journey';
import { ApprovalStageBadge } from '@/components/approvals/approval-stage-badge';
import { APPROVAL_STATUS_LABEL, APPROVAL_STATUS_BADGE, APPROVAL_TERMINAL } from '@/components/approvals/status';
import { SpecParticipantsPanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/spec-participants-panel';
import { SpecAgentPane } from '@/app/(app)/[owner]/[repo]/docs/[docId]/spec-agent-pane';
import { MentionTextarea } from '@/components/mention-textarea';
import { MarkdownText } from '@/components/markdown-text';
import { relativeTime as when } from '@/lib/relative-time';
import { ChevronRight, Sparkles, MessageSquare, Loader2, PenLine, ArrowRight, Lock, ShieldCheck, Ban, SmilePlus } from 'lucide-react';

interface Revision { id?: string; revision_number?: number; content_html?: string; content_text?: string }
interface WorkspaceDoc {
  id: string; title: string; readiness?: string | null; is_locked?: boolean;
  scaffold_generated?: boolean;
  owner?: string | null; repo?: string | null;
  folder_name?: string | null; product?: { id: string; name: string } | null;
  current_revision?: Revision | null;
}

const READINESS_LABEL: Record<string, string> = { agent_ready: 'Approved', in_review: 'In review', draft: 'Draft' };
const readinessPill = (r?: string | null) => (r === 'agent_ready' ? 'pill-ok' : r === 'in_review' ? 'pill-warn' : 'pill-muted');

// Approval run (subset of RunOut) — same shape ApprovalJourney/ApprovalStageBadge already consume.
interface Run {
  id: string; workflow_name: string | null; status: string;
  current_position: number; current_stage: { name: string } | null;
}
// Aggregated emoji reactions, keyed by emoji (matches the comments API's _reactions_map).
type Reactions = Record<string, { count: number; mine: boolean }>;
interface DocComment {
  id: string; parent_comment_id: string | null; body: string;
  author_username?: string; resolved?: boolean; anchor_text?: string | null;
  line_start?: number | null; line_end?: number | null;
  created_at?: string; reactions?: Reactions;
}
interface ParticipantsMe { me?: { capabilities?: string[] } }

const QUICK_EMOJIS = ['👍', '👎', '🎉', '❤️', '🚀', '👀', '😄', '🤔'];

export function DocumentView({ slug, docId }: { slug: string; docId: string }) {
  const { data: doc, loading, error, refetch } = useApi<WorkspaceDoc>(`/workspaces/${slug}/documents/${docId}`);
  const { data: participants, refetch: refetchParticipants } =
    useApi<ParticipantsMe>(`/workspaces/${slug}/documents/${docId}/participants`);
  const [tab, setTab] = useState<'comments' | 'ai'>('comments');
  // Bumped after an approval action to remount the (self-fetching) journey/badge/reviewer panels.
  const [approvalRefresh, setApprovalRefresh] = useState(0);
  const myCaps = participants?.me?.capabilities ?? [];
  const canApprove = myCaps.includes('approve');       // human editor who can govern + doc in review
  const canComment = myCaps.includes('comment');       // any reader with access
  const onApprovalChanged = () => { setApprovalRefresh((n) => n + 1); refetchParticipants(); refetch(); };

  if (loading) {
    return <div className="flex h-full items-center justify-center bg-background"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
  }
  if (error || !doc) {
    return <div className="flex h-full items-center justify-center bg-background text-sm text-destructive">Couldn&apos;t load this document.</div>;
  }

  const md = doc.current_revision?.content_text?.trim();
  const html = doc.current_revision?.content_html?.trim();
  const readiness = doc.readiness ? (READINESS_LABEL[doc.readiness] ?? doc.readiness) : null;
  const revNum = doc.current_revision?.revision_number;
  const repoBound = !!(doc.owner && doc.repo);
  const productName = doc.product?.name;
  const folder = doc.folder_name;

  return (
    <div className="flex h-full min-h-0 flex-col bg-background">
      {/* Breadcrumb header */}
      <div className="flex h-14 shrink-0 items-center gap-2 border-b border-border bg-card px-5">
        <Link href={`/workspaces/${slug}/docs`} className="text-[13px] text-muted-foreground hover:text-foreground">Documents</Link>
        {productName && (<><ChevronRight className="h-3.5 w-3.5 text-border" /><span className="text-[13px] text-muted-foreground">{productName}</span></>)}
        {folder && (<><ChevronRight className="h-3.5 w-3.5 text-border" /><span className="text-[13px] text-muted-foreground">{folder}</span></>)}
        <ChevronRight className="h-3.5 w-3.5 text-border" />
        <span className="min-w-0 truncate text-[13.5px] font-semibold">{doc.title || 'Untitled'}</span>
        <div className="ml-auto flex items-center gap-2">
          {revNum != null && (
            <span className="inline-flex items-center gap-1.5 rounded-[8px] border border-border bg-card px-2 py-1 text-[12px]">
              <span className="font-mono font-semibold">v{revNum}</span>
              {readiness && <span className="text-muted-foreground">{readiness}</span>}
            </span>
          )}
          <ApprovalStageBadge key={approvalRefresh} slug={slug} docId={docId} />
          <button
            onClick={() => setTab('ai')}
            title="Ask about this document"
            className="flex h-8 w-8 items-center justify-center rounded-[9px] border border-border bg-card text-primary hover:bg-muted"
          >
            <Sparkles className="h-[15px] w-[15px]" />
          </button>
          <Button asChild size="sm" variant="outline" className="h-8 gap-1.5">
            <Link href={`/builder?ws=${slug}&doc=${docId}`}><PenLine className="h-3.5 w-3.5" /> Open in Ask</Link>
          </Button>
        </div>
      </div>

      <div className="flex min-h-0 flex-1">
        {/* Document body — a card on the canvas */}
        <div className="min-w-0 flex-1 overflow-y-auto px-6 py-8">
          <div className="mx-auto max-w-[760px]">
            <div className="mb-4 flex flex-wrap items-center gap-2">
              {readiness && <span className={`pill ${readinessPill(doc.readiness)}`}><span className="dot" />{readiness}</span>}
              {doc.is_locked && <span className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[11px] text-muted-foreground"><Lock className="h-3 w-3" /> Locked</span>}
            </div>
            <div className="rounded-[16px] border border-border bg-card p-10 shadow-panel">
              <h1 className="mb-5 text-[28px] font-semibold leading-tight tracking-tight">{doc.title || 'Untitled'}</h1>
              {md ? (
                <article className="prose prose-sm max-w-none dark:prose-invert" dangerouslySetInnerHTML={{ __html: renderMarkdown(md) }} />
              ) : html ? (
                <article className="prose prose-sm max-w-none dark:prose-invert" dangerouslySetInnerHTML={{ __html: html }} />
              ) : (
                <p className="py-10 text-sm text-muted-foreground">This document has no content yet.</p>
              )}
            </div>
          </div>
        </div>

        {/* Right rail — AI chat + Comments tabs */}
        <aside className="flex w-[352px] shrink-0 flex-col overflow-hidden border-l border-border bg-card">
          <div className="flex shrink-0 gap-0.5 border-b border-border p-2">
            <RailTab active={tab === 'comments'} onClick={() => setTab('comments')} icon={MessageSquare}>Comments</RailTab>
            <RailTab active={tab === 'ai'} onClick={() => setTab('ai')} icon={Sparkles}>AI chat</RailTab>
          </div>

          {tab === 'comments' ? (
            <div className="min-h-0 flex-1 overflow-y-auto p-3">
              <div className="mb-2 px-1 text-[10.5px] font-semibold uppercase tracking-[.07em] text-muted-foreground">Approval</div>
              <ApproversBlock slug={slug} docId={docId} canApprove={canApprove} onChanged={onApprovalChanged} />
              <ApprovalJourney key={approvalRefresh} slug={slug} docId={docId} />
              <div className="mt-3"><SpecParticipantsPanel key={approvalRefresh} slug={slug} docId={docId} title={doc.title} /></div>
              <div className="mt-3 mb-2 px-1 text-[10.5px] font-semibold uppercase tracking-[.07em] text-muted-foreground">Comments</div>
              <CommentsList slug={slug} docId={docId} canComment={canComment} />
            </div>
          ) : (
            <div className="flex min-h-0 flex-1 flex-col">
              {repoBound ? (
                <SpecAgentPane
                  owner={doc.owner!}
                  repo={doc.repo!}
                  docId={docId}
                  currentContent={doc.current_revision?.content_text || ''}
                  isLocked={!!doc.is_locked}
                  onApplied={() => refetch()}
                />
              ) : (
                <div className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center">
                  <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary"><Sparkles className="h-6 w-6" /></span>
                  <p className="text-sm text-muted-foreground">Ask Ramanaos to draft, refine, or scan this document — the chat opens in Ask with the doc attached.</p>
                  <Button asChild size="sm" className="gap-1.5">
                    <Link href={`/builder?ws=${slug}&doc=${docId}`}>Open in Ask <ArrowRight className="h-3.5 w-3.5" /></Link>
                  </Button>
                </div>
              )}
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}

function RailTab({ active, onClick, icon: Icon, children }: { active: boolean; onClick: () => void; icon: typeof Sparkles; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      className={cn('flex flex-1 items-center justify-center gap-1.5 rounded-[8px] py-1.5 text-[12.5px] font-semibold transition-colors',
        active ? 'bg-accent text-primary' : 'text-muted-foreground hover:bg-muted')}
    >
      <Icon className="h-3.5 w-3.5" /> {children}
    </button>
  );
}

// Approvers block — the human decision surface for the doc's live approval run (atlas #680/#681).
// Reuses the runs endpoint (same shape ApprovalJourney/ApprovalStageBadge read) and the approve/reject
// helper pattern from the workspace Approvals inbox. Renders nothing when the doc has no runs (the
// ApprovalJourney below then shows its own "no runs yet" note). Each action is offered only in the
// run state the engine actually accepts it — Approve at awaiting_final_approval, Request changes at
// awaiting_agent/blocked — and only when the caller holds the `approve` capability.
function ApproversBlock({
  slug, docId, canApprove, onChanged,
}: { slug: string; docId: string; canApprove: boolean; onChanged: () => void }) {
  const { data: runs, refetch } = useApi<Run[]>(`/workspaces/${slug}/approvals/runs?document_id=${docId}`);
  const [busy, setBusy] = useState(false);
  const list = Array.isArray(runs) ? runs : [];
  // Prefer a live (non-terminal) run; else the most recent (list is created_at desc) — matches the badge.
  const live = list.find((r) => !APPROVAL_TERMINAL.has(r.status)) ?? list[0] ?? null;
  if (!live) return null;

  const act = async (path: string, ok: string, body?: any) => {
    setBusy(true);
    try {
      await apiFetch(`/workspaces/${slug}/approvals/runs/${live.id}/${path}`,
        { method: 'POST', ...(body ? { body: JSON.stringify(body) } : {}) });
      toast.success(ok);
      await refetch();
      onChanged();
    } catch (e: any) { toast.error(e?.message || 'Action failed'); } finally { setBusy(false); }
  };
  const approve = () => act('approve', 'Approved & locked');
  const requestChanges = () => {
    const reason = window.prompt('Request changes — what needs to change?');
    if (reason) act('reject', 'Sent back for changes', { reason });
  };

  const canApproveNow = live.status === 'awaiting_final_approval';
  const canRejectNow = live.status === 'awaiting_agent' || live.status === 'blocked';
  const showActions = canApprove && (canApproveNow || canRejectNow);

  return (
    <div className="mb-3 rounded-[10px] border border-border p-3">
      <div className="flex items-center gap-2">
        <span className="min-w-0 truncate text-[12.5px] font-semibold">{live.workflow_name || 'Approval'}</span>
        <span className={cn('ml-auto shrink-0 inline-flex items-center rounded-full px-2 py-0.5 text-[10.5px] font-medium',
          APPROVAL_STATUS_BADGE[live.status] || 'bg-muted text-muted-foreground')}>
          {APPROVAL_STATUS_LABEL[live.status] || live.status}
        </span>
      </div>
      {live.current_stage && !APPROVAL_TERMINAL.has(live.status) && (
        <div className="mt-1 text-[11.5px] text-muted-foreground">Stage {live.current_position + 1}: {live.current_stage.name}</div>
      )}
      {showActions && (
        <div className="mt-2.5 flex flex-wrap gap-1.5">
          {canApproveNow && (
            <Button size="sm" className="h-7 gap-1 px-2 text-xs" onClick={approve} disabled={busy}>
              {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <ShieldCheck className="h-3 w-3" />} Approve
            </Button>
          )}
          {canRejectNow && (
            <Button size="sm" variant="outline" className="h-7 gap-1 px-2 text-xs" onClick={requestChanges} disabled={busy}>
              <Ban className="h-3 w-3" /> Request changes
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

// Interactive comment threads for the document (workspace-scoped comments API). Flat rendering of
// top-level comments with nested replies (via parent_comment_id); each comment supports reply,
// resolve/reopen, and emoji reactions, plus a bottom composer for a new top-level comment. All writes
// reuse the exact endpoints line-comments-view uses; after each mutation we refetch the list.
function CommentsList({ slug, docId, canComment }: { slug: string; docId: string; canComment: boolean }) {
  const base = `/workspaces/${slug}/documents/${docId}`;
  const { data, refetch } = useApi<DocComment[]>(`${base}/comments`);
  const all = Array.isArray(data) ? data : [];
  const top = all.filter((c) => !c.parent_comment_id);
  const childrenOf = (id: string) => all.filter((c) => c.parent_comment_id === id);

  const toggleResolve = async (id: string) => {
    try { await apiFetch(`${base}/comments/${id}/resolve`, { method: 'PATCH' }); refetch(); }
    catch (e: any) { toast.error(e?.message || 'Failed to update comment'); }
  };
  const react = async (id: string, emoji: string) => {
    try { await apiFetch(`${base}/comments/${id}/reactions`, { method: 'POST', body: JSON.stringify({ emoji }) }); refetch(); }
    catch (e: any) { toast.error(e?.message || 'Failed to react'); }
  };
  const reply = async (parentId: string, body: string) => {
    try { await apiFetch(`${base}/comments`, { method: 'POST', body: JSON.stringify({ body, parent_comment_id: parentId }) }); refetch(); }
    catch (e: any) { toast.error(e?.message || 'Failed to reply'); throw e; }   // keep the composer open on failure
  };
  const addTopLevel = async (body: string) => {
    try { await apiFetch(`${base}/comments`, { method: 'POST', body: JSON.stringify({ body }) }); refetch(); toast.success('Comment added'); }
    catch (e: any) { toast.error(e?.message || 'Failed to add comment'); throw e; }
  };

  return (
    <div className="space-y-2.5">
      {top.length === 0 && <p className="px-1 py-2 text-[12px] text-muted-foreground">No comments yet.</p>}
      {top.map((c) => (
        <CommentThread key={c.id} c={c} childrenOf={childrenOf} slug={slug} canComment={canComment}
          onReply={reply} onReact={react} onToggleResolve={toggleResolve} />
      ))}
      {canComment && <TopLevelComposer slug={slug} onSubmit={addTopLevel} />}
    </div>
  );
}

// A single comment card + its nested replies + an inline reply composer. Recurses so replies-to-replies
// nest (arbitrary depth), mirroring line-comments-view's CommentCard in the rail's compact styling.
function CommentThread({
  c, childrenOf, depth = 0, slug, canComment, onReply, onReact, onToggleResolve,
}: {
  c: DocComment; childrenOf: (id: string) => DocComment[]; depth?: number; slug: string; canComment: boolean;
  onReply: (parentId: string, body: string) => Promise<void>;
  onReact: (id: string, emoji: string) => void;
  onToggleResolve: (id: string) => void;
}) {
  const [replyOpen, setReplyOpen] = useState(false);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const replies = childrenOf(c.id);

  const submit = async () => {
    if (!draft.trim() || busy) return;
    setBusy(true);
    try { await onReply(c.id, draft.trim()); setDraft(''); setReplyOpen(false); } finally { setBusy(false); }
  };

  return (
    <div className={cn(depth > 0 && 'mt-2 border-l border-border pl-3')}>
      <div className={cn('rounded-[10px] border border-border p-2.5', c.resolved && 'opacity-60')}>
        <div className="mb-1 flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
          <span className="font-semibold text-foreground">{c.author_username || 'Someone'}</span>
          {c.created_at && <span title={when(c.created_at).abs}>· {when(c.created_at).rel}</span>}
          {c.resolved && <span className="text-success">· resolved</span>}
          {canComment && (
            <button type="button" className="ml-auto hover:text-foreground" onClick={() => onToggleResolve(c.id)}>
              {c.resolved ? 'Reopen' : 'Resolve'}
            </button>
          )}
        </div>
        {c.anchor_text && <div className="mb-1 rounded bg-warning/10 px-1.5 py-0.5 text-[11px] text-warning">“{c.anchor_text}”</div>}
        <MarkdownText content={c.body} className="text-[12.5px] leading-[18px]" />
        <RailReactions reactions={c.reactions || {}} onReact={(e) => onReact(c.id, e)} readOnly={!canComment} />

        {canComment && (replyOpen ? (
          <div className="mt-2">
            <MentionTextarea slug={slug} value={draft} onChange={(e) => setDraft(e.target.value)} rows={2}
              autoFocus placeholder="Reply… @ people" className="text-sm" />
            <div className="mt-1 flex justify-end gap-2">
              <Button variant="ghost" size="sm" className="h-7 px-2 text-xs" onClick={() => { setReplyOpen(false); setDraft(''); }}>Cancel</Button>
              <Button size="sm" className="h-7 px-3 text-xs" onClick={submit} disabled={busy || !draft.trim()}>
                {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Reply'}
              </Button>
            </div>
          </div>
        ) : (
          <button type="button" className="mt-1 text-[11px] text-muted-foreground hover:text-foreground" onClick={() => setReplyOpen(true)}>
            Reply
          </button>
        ))}
      </div>
      {replies.map((r) => (
        <CommentThread key={r.id} c={r} childrenOf={childrenOf} depth={depth + 1} slug={slug} canComment={canComment}
          onReply={onReply} onReact={onReact} onToggleResolve={onToggleResolve} />
      ))}
    </div>
  );
}

// Reaction chips + an add-reaction picker (compact rail variant of line-comments-view's ReactionBar).
// Clicking an existing chip toggles your own reaction; the "+" opens a small palette. Read-only shows
// existing chips only (no toggling, no picker).
function RailReactions({ reactions, onReact, readOnly }: { reactions: Reactions; onReact: (emoji: string) => void; readOnly: boolean }) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const chips = Object.entries(reactions).filter(([, v]) => v.count > 0);
  if (readOnly && chips.length === 0) return null;
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1">
      {chips.map(([emoji, v]) => (
        <button key={emoji} type="button" disabled={readOnly} onClick={() => onReact(emoji)}
          className={cn('flex items-center gap-1 rounded-full border px-1.5 py-0.5 text-[11px] leading-none',
            v.mine ? 'border-primary bg-primary/10 text-foreground' : 'bg-background hover:bg-accent/40',
            readOnly && 'cursor-default hover:bg-background')}
          title={readOnly ? undefined : v.mine ? 'Remove your reaction' : 'React'}>
          <span>{emoji}</span>
          <span className="tabular-nums text-muted-foreground">{v.count}</span>
        </button>
      ))}
      {!readOnly && (
        <div className="relative">
          <button type="button" onClick={() => setPickerOpen((o) => !o)}
            className="flex h-5 items-center rounded-full border bg-background px-1.5 text-[11px] text-muted-foreground hover:bg-accent/40"
            title="Add reaction" aria-label="Add reaction">
            <SmilePlus className="h-3 w-3" />
          </button>
          {pickerOpen && (
            <>
              <div className="fixed inset-0 z-10" onClick={() => setPickerOpen(false)} />
              <div className="absolute left-0 z-20 mt-1 flex gap-0.5 rounded-md border bg-popover p-1 shadow-md">
                {QUICK_EMOJIS.map((e) => (
                  <button key={e} type="button" className="rounded px-1 py-0.5 text-sm hover:bg-accent"
                    onClick={() => { onReact(e); setPickerOpen(false); }}>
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

// Bottom composer for a new top-level (doc-level) comment. The comments POST accepts a body-only
// payload (no line anchor) — confirmed against the live API — so the rail can add a comment without a
// line selection, matching the design.
function TopLevelComposer({ slug, onSubmit }: { slug: string; onSubmit: (body: string) => Promise<void> }) {
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!draft.trim() || busy) return;
    setBusy(true);
    try { await onSubmit(draft.trim()); setDraft(''); } finally { setBusy(false); }
  };
  return (
    <div className="border-t border-border pt-2.5">
      <MentionTextarea slug={slug} value={draft} onChange={(e) => setDraft(e.target.value)} rows={2}
        placeholder="Comment or @mention…" className="text-sm" />
      <div className="mt-1 flex justify-end">
        <Button size="sm" className="h-7 px-3 text-xs" onClick={submit} disabled={busy || !draft.trim()}>
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Comment'}
        </Button>
      </div>
    </div>
  );
}
