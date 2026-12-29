'use client';

/**
 * DocumentView — the single, canonical document editor. Every document open lands here; there is no
 * other editor (the repo route redirects here, and Ask only links in). The flow, per the redesign:
 *
 *   BEFORE approval:
 *     • The document body — with its comment threads rendered ON the document itself (bottom section).
 *     • Right rail = the document's AI chat, and nothing else (SpecAgentPane for repo-bound specs, the
 *       inline workspace chat for repo-less ones). No tabs.
 *     • Header = the people it's shared with (avatars, with a comment badge + an approved tick), the
 *       version pill, History, Edit / Done, and Share. Sharing / access / participants live in the
 *       Share dialog; approval status + Approve / Request changes live in the avatar popover. The
 *       Assistant ⟷ Comments rail toggle is NOT here — it sits in the edit toolbar above the doc,
 *       only while editing (reading view renders comments inline instead).
 *
 *   AFTER everyone approves (readiness agent_ready / locked):
 *     • The rail gains tabs — AI (first) · Readiness · Context · Runs — the post-approval workspace.
 *     • The body shows the "locked" banner; comments are archived with the version.
 *
 * Write-side reuses proven endpoints (no new contracts): comments under
 * /workspaces/{slug}/documents/{docId}; approval-run approve/reject under
 * /workspaces/{slug}/approvals/runs/{id}; readiness under …/documents/{docId}/readiness. Actions are
 * capability-gated off the participants resolver so the UI never offers an action the API rejects.
 */

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import Link from '@/components/app-link';
import { useSearchParams } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { useApi, apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { SpecAgentPane } from '@/app/(app)/[owner]/[repo]/docs/[docId]/spec-agent-pane';
import { SessionChat } from '@/components/builder/session-chat';
import { ChatHistoryPopover } from '@/components/builder/chat-history-popover';
import { BuilderContext } from '@/app/(app)/builder/builder-context';
import { BuilderRuns } from '@/app/(app)/builder/builder-runs';
// Post-approval workspace panels — migrated from the Builder's Canvas so the single document editor
// carries every artifact tab (the Canvas is being removed from Ask). Each gates on repo-binding the
// same way the Canvas did, so a repo-less workspace spec shows the same empty states it always did.
import { BuilderResume } from '@/app/(app)/builder/builder-resume';
import { BuilderDecisions } from '@/app/(app)/builder/builder-decisions';
import { SpecPreviewPane } from '@/components/preview/spec-preview-pane';
import { SpecParticipantsPanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/spec-participants-panel';
import { DocumentPropertiesPanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/document-properties-panel';
import { AcAttributionPanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/ac-attribution-panel';
import { DocumentGovernancePanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/document-governance-panel';
import { ApprovalJourney } from '@/components/approvals/approval-journey';
import { WorkspaceShareDialog } from '@/app/(app)/documents/share-dialog';
import { RequestReviewDialog } from './request-review-dialog';
import { DocumentTabsBar, useDocumentTabPanelProps, useHasDocumentTabs } from '@/app/(app)/workspaces/[slug]/docs/document-tabs';
import { TAB_STRIP_HEADER } from '@/components/documents/editor-tabs';
import { OutlineRailDock, type OutlineItem, parseSections } from '@/components/documents/doc-outline-rail';
import { DocumentReadingSurface } from '@/components/documents/document-reading-surface';
import { RichDocumentEditor } from '@/components/documents/editor/rich-document-editor';
import { LivePresence, useLiveDoc } from '@/components/documents/editor/live-doc';
import { renderMarkdown } from '@/lib/render-markdown';
import { describeVisualAnchor } from '@/lib/visual-anchor';
import { EnhancementsPanel } from '@/components/documents/enhancements-panel';
import { MentionTextarea } from '@/components/mention-textarea';
import { MarkdownText } from '@/components/markdown-text';
import {
  AttachButton, CommentFiles, ComposerFileStrip, DropOverlay, useCommentFiles, useFileDrop, type CommentFileItem,
} from '@/components/documents/comment-files';
import { StageMapInfo } from '@/components/documents/stage-map';
import { PanelResizeHandle, useAlignedPanelWidth, usePanelWidth } from '@/components/documents/side-panel-resize';
import { CommentComposer } from '@/components/documents/comment-composer';
import { CommentEditBox, CommentOwnerContext, OwnCommentMenu, type CommentOwner } from '@/components/documents/comment-own-actions';
import { relativeTime as when } from '@/lib/relative-time';
import {
  ChevronRight, Sparkles, MessageSquare, Loader2, Lock, ShieldCheck, Ban, SmilePlus,
  ArrowRight, Radar, Network, Activity, CheckCircle2, Share2, Check, Clock, UserCheck,
  History, ArrowLeft, FileText, GitCommitHorizontal, BookOpen,
  LayoutGrid, ScrollText, Monitor, SlidersHorizontal, GitPullRequestArrow,
  X, ChevronDown, Eye, Tag, RotateCcw, Upload, AlertTriangle, PencilLine,
} from 'lucide-react';

interface Revision { id?: string; revision_number?: number; base_revision_number?: number | null; content_html?: string; content_text?: string; editor_username?: string | null; summary?: string | null }
interface WorkspaceDoc {
  id: string; title: string; readiness?: string | null; is_locked?: boolean;
  scaffold_generated?: boolean;
  parse_status?: string | null;   // set = an UPLOADED knowledge doc (read-only reference); null = authored
  owner?: string | null; repo?: string | null;
  folder_name?: string | null;
  current_revision?: Revision | null;
  draft_revision?: Revision | null;
  // Workspace-defined lifecycle stage (each mapped to a built-in phase).
  stage?: DocStage | null;
  revisions?: HistoryRevision[];
}

const READINESS_LABEL: Record<string, string> = { agent_ready: 'Approved', in_review: 'In review', draft: 'Draft' };
const readinessPill = (r?: string | null) => (r === 'agent_ready' ? 'pill-ok' : r === 'in_review' ? 'pill-warn' : 'pill-muted');

// Whether the document body can be directly block-edited. Editors (edit/approve caps) may edit while
// the doc is OPEN — not once every requested reviewer has approved (or the readiness gate marked it
// agent-ready / locked), not on an UPLOADED knowledge doc (parse_status set — read-only reference by
// design), and only when there's markdown to round-trip (or the doc is genuinely empty). This is the
// SINGLE source of truth shared by the render (canEditDirect) and the "open straight into edit mode"
// effect, so the two can never disagree about whether the editor should be shown.
type ReviewLite = { reviewer_username: string; status: string };
// One height (36px, border included) for the doc toolbar row and every side-panel header (Comments,
// the assistant's History row), so their bottom lines run as one straight line across the page.
const PANEL_HEADER_H = 'h-9';

function canEditDocDirectly(
  doc: {
    current_revision?: { content_text?: string | null; content_html?: string | null } | null;
    readiness?: string | null; is_locked?: boolean | null; parse_status?: string | null;
  } | null | undefined,
  reviews: unknown,
  myCaps: string[],
): boolean {
  if (!doc) return false;
  const md = doc.current_revision?.content_text?.trim();
  const html = doc.current_revision?.content_html?.trim();
  const isUploadedKnowledge = !!doc.parse_status;
  const list: ReviewLite[] = Array.isArray(reviews) ? (reviews as ReviewLite[]) : [];
  const latest = new Map<string, string>();
  for (const rv of list) if (rv && !latest.has(rv.reviewer_username)) latest.set(rv.reviewer_username, rv.status);
  const names = [...latest.keys()];
  const allApproved = names.length > 0 && names.every((n) => latest.get(n) === 'approved');
  const approved = allApproved || doc.readiness === 'agent_ready' || !!doc.is_locked;
  const canEdit = myCaps.includes('edit') || myCaps.includes('approve');
  return canEdit && !approved && !doc.is_locked && !isUploadedKnowledge && (!!md || !html);
}

// Whether `username` has been asked to review this doc and hasn't answered yet (their latest review
// request is still pending). Such a reviewer opens the doc in the reading view, not the editor.
export function hasPendingReviewFor(reviews: unknown, username: string | null | undefined): boolean {
  if (!username || !Array.isArray(reviews)) return false;
  const mine = (reviews as ReviewLite[]).find((rv) => rv?.reviewer_username === username);
  return mine?.status === 'pending';
}

// Aggregated emoji reactions, keyed by emoji (matches the comments API's _reactions_map).
type Reactions = Record<string, { count: number; mine: boolean }>;
interface DocComment {
  id: string; parent_comment_id: string | null; body: string;
  author_username?: string; resolved?: boolean; anchor_text?: string | null;
  line_start?: number | null; line_end?: number | null;
  revision_number?: number | null;   // the version this comment belongs to (set on create)
  created_at?: string; edited_at?: string | null; reactions?: Reactions;
  attachments?: CommentFileItem[];   // files on the comment
  pending?: boolean;   // an unsubmitted batch-review draft (the API only returns your own)
  batch_id?: string | null;       // the submitted review this comment went out with
  submitted_at?: string | null;
  resolved_by_username?: string | null;
}

/** A submitted review, for the Resolved tab: its comments, numbered in the order reviews were submitted. */
export interface ReviewRound<C> {
  key: string; n: number | null; author: string | null; version: number | null; submittedAt: string | null;
  comments: C[]; resolvedBy: string[];
}

/**
 * Group resolved top-level comments by the review they were submitted in. Rounds are numbered over ALL
 * of the document's submitted reviews (open ones included, so a round keeps its number), newest first;
 * comments that weren't part of a review come last, as one group with no number.
 */
export function groupByRound<C extends { batch_id?: string | null; submitted_at?: string | null; author_username?: string;
  revision_number?: number | null; resolved_by_username?: string | null; created_at?: string }>(allTop: C[], resolved: C[]): ReviewRound<C>[] {
  const first = new Map<string, C>();
  for (const c of allTop) {
    if (!c.batch_id) continue;
    const cur = first.get(c.batch_id);
    if (!cur || (c.submitted_at ?? '') < (cur.submitted_at ?? '')) first.set(c.batch_id, c);
  }
  const order = [...first.entries()].sort((a, b) => (a[1].submitted_at ?? a[1].created_at ?? '').localeCompare(b[1].submitted_at ?? b[1].created_at ?? ''));
  const num = new Map(order.map(([id], i) => [id, i + 1]));
  const groups = new Map<string, ReviewRound<C>>();
  for (const c of resolved) {
    const key = c.batch_id && num.has(c.batch_id) ? c.batch_id : '';
    let g = groups.get(key);
    if (!g) {
      const head = key ? first.get(key)! : null;
      g = { key, n: key ? num.get(key)! : null, author: head?.author_username ?? null,
        version: head?.revision_number ?? null, submittedAt: head?.submitted_at ?? null, comments: [], resolvedBy: [] };
      groups.set(key, g);
    }
    g.comments.push(c);
    if (c.resolved_by_username && !g.resolvedBy.includes(c.resolved_by_username)) g.resolvedBy.push(c.resolved_by_username);
  }
  return [...groups.values()].sort((a, b) => (b.n ?? 0) - (a.n ?? 0));   // newest first; no round (0) last
}

interface Participant { user_id: string; username: string; type: string; role: string | null; source: string }
interface ParticipantsResp { me?: { username?: string; capabilities?: string[] }; participants?: Participant[] }
// A per-reviewer review (the review model behind "Request review" → approve / request changes).
interface Review { id: string; reviewer_username: string; status: string; created_at?: string }

const QUICK_EMOJIS = ['👍', '👎', '🎉', '❤️', '🚀', '👀', '😄', '🤔'];

// The post-approval rail tabs. Pre-approval the rail is always the AI chat (no tabs). The workspace
// tabs (plan…approvals) migrated from the Builder Canvas so the editor is the single home for them.
type Tab = 'ai' | 'readiness' | 'enhancements' | 'context' | 'runs' | 'plan' | 'decisions' | 'preview' | 'details' | 'approvals';

// Deterministic avatar tint from a username (each person gets a stable, distinct chip color).
const AVATAR_COLORS = ['#4F46E5', '#0F766E', '#7C3AED', '#B45309', '#BE123C', '#2563EB', '#047857'];
function avatarColor(name: string) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
  return AVATAR_COLORS[h % AVATAR_COLORS.length];
}
function initials(name?: string | null) {
  if (!name) return '?';
  const parts = name.replace(/[^a-zA-Z0-9]+/g, ' ').trim().split(' ').filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return name.slice(0, 2).toUpperCase();
}

/** A button inside the header's connected version group (26px inside the 32px group). */
const SEGMENT = 'inline-flex h-[26px] shrink-0 items-center rounded-[7px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50';

export function DocumentView({ slug, docId }: { slug: string; docId: string }) {
  const { data: doc, loading, error, refetch } = useApi<WorkspaceDoc>(`/workspaces/${slug}/documents/${docId}`);
  const qc = useQueryClient();
  // Documents tabs: the header row is the tab bar (Documents + open documents, this one active) with this
  // document's controls on the right; the body below is the active tab's panel.
  const tabPanel = useDocumentTabPanelProps();
  const hasTabs = useHasDocumentTabs();
  // With tabs the row is exactly a tab tall (h-11), so the tabs sit right under the app's top bar.
  const headerRow = cn('flex shrink-0 gap-2', hasTabs ? cn('h-11 items-stretch pr-4', TAB_STRIP_HEADER) : 'h-14 items-center border-b border-border bg-card px-5');
  const { data: participants, loading: participantsLoading, refetch: refetchParticipants } =
    useApi<ParticipantsResp>(`/workspaces/${slug}/documents/${docId}/participants`);
  const { data: reviews, loading: reviewsLoading, refetch: refetchReviews } =
    useApi<Review[]>(`/workspaces/${slug}/documents/${docId}/reviews`);
  const [tab, setTab] = useState<Tab>('ai');
  const [shareOpen, setShareOpen] = useState(false);
  // Right side panel: the assistant (once approved: the tabbed workspace), the Comments list, or closed.
  // Closed by default so the document gets the full width; the Assistant / Comments tabs in the side bar
  // on the right open it (click the open one again to collapse it), as do "Add to chat", clicking a
  // comment highlight and the approved banner's "Next steps".
  const [rail, setRail] = useState<'ai' | 'comments' | null>(null);
  const toggleRail = (r: 'ai' | 'comments') => setRail((cur) => (cur === r ? null : r));
  // Each side panel's width (drag its left edge; remembered per panel on this browser). Its narrowest —
  // and default — width puts the panel's left edge right under the divider between the people (AL) and
  // the version (v10) in the header, so the two line up; measured, because the header's width varies.
  const alignedPanelWidth = useAlignedPanelWidth(!!rail);
  const panelWidth = usePanelWidth(rail ?? 'comments', alignedPanelWidth);
  // Open a tab of the assistant / workspace panel (opening the panel if it's closed).
  const showRailTab = (t: Tab) => { setTab(t); setRail('ai'); };
  // The live markdown while editing (updated on every keystroke), so the section mini-map tracks the
  // draft — not the last-published revision — as you add / rename headings mid-edit.
  const [liveMd, setLiveMd] = useState<string | null>(null);
  const [viewingRev, setViewingRev] = useState<number | null>(null);
  // "Add to chat" from a text selection → seed the doc's AI chat composer with the quote as a reference.
  const [chatSeed, setChatSeed] = useState<{ text: string; nonce: number } | null>(null);
  // The document mini-map: one dash per section (parsed from the markdown headings), a
  // references/sources heading flagged as the accent-coloured citations marker, and an amber activity
  // dot on any section that carries an unresolved comment. The reading surface injects matching ids.
  const scrollRef = useRef<HTMLDivElement>(null);
  // One shared fetch of the document's comments feeds EVERYTHING that draws them — the inline
  // highlights in the editor, the section mini-map dots, and the Comments rail — so a single refetch
  // after any mutation keeps them all in step (no more "refresh to see it"). Handlers below all route
  // through `refetchComments`.
  const { data: allComments, refetch: refetchComments } = useApi<DocComment[]>(`/workspaces/${slug}/documents/${docId}/comments`);
  const commentList = useMemo(() => (Array.isArray(allComments) ? allComments : []), [allComments]);
  // Comments belong to the version they were made on (their `revision_number`). The rail, the inline
  // highlights, the mini-map dots and the count all show ONLY the CURRENT version's threads — a comment
  // with no version recorded (legacy) is treated as unversioned and always shown. A thread's visibility
  // is decided by its ROOT comment, so replies always travel with their thread.
  const currentRevNumber = viewingRev ?? doc?.current_revision?.revision_number ?? null;
  const visibleComments = useMemo(() => {
    if (currentRevNumber == null) return commentList;
    const byId = new Map(commentList.map((x) => [x.id, x] as const));
    return commentList.filter((c) => {
      let root: DocComment | undefined = c;
      while (root && root.parent_comment_id) root = byId.get(root.parent_comment_id);
      if (!root) return false;
      return (root.revision_number ?? currentRevNumber) === currentRevNumber;
    });
  }, [commentList, currentRevNumber]);
  // Unresolved top-level threads (current version) — the badge on the Comments rail toggle.
  const openCommentCount = useMemo(
    () => visibleComments.filter((c) => !c.parent_comment_id && !c.resolved && !c.pending).length,
    [visibleComments],
  );
  const outline: OutlineItem[] = useMemo(() => {
    // While editing, parse the LIVE draft so the mini-map matches what's on screen; otherwise the
    // published revision. The editor decorates its own headings with matching ids (HeadingOutlineIds).
    const md = ((liveMd ?? doc?.current_revision?.content_text) || '').trim();
    const cs = visibleComments;   // current-version threads only
    const sections = parseSections(md);
    // Text before the first heading belongs to no section, so a comment anchored up there (e.g. an
    // intro paragraph under the title) wouldn't light any dash. Fold it into the first dash.
    const firstHeading = md.search(/^#{1,2}\s+/m);
    const intro = firstHeading > 0 ? md.slice(0, firstHeading) : '';
    return sections.map((s, i) => ({
      id: s.id, label: s.label, kind: s.kind,
      hasActivity: cs.some((c) => !c.resolved && c.anchor_text
        && (s.text.includes(c.anchor_text) || (i === 0 && !!intro && intro.includes(c.anchor_text)))),
    }));
  }, [liveMd, doc?.current_revision?.content_text, visibleComments]);

  // Anchored comments, painted as inline highlights in the editor (edit mode) — the same signal the
  // reading surface draws with <mark class="doc-cmt">. Top-level threads only; replies inherit the
  // parent's anchor, so highlighting them again would just stack on the same span.
  const commentAnchors = useMemo(
    () => visibleComments
      .filter((c) => !c.parent_comment_id && c.anchor_text)
      .map((c) => ({ id: c.id, anchor_text: c.anchor_text as string, resolved: !!c.resolved })),
    [visibleComments],
  );

  // ── comment cross-linking (document ⟷ Comments rail) ──────────────────────────
  // `focused` = the thread the user last pointed at, and from WHICH side. Setting it reveals the thread
  // on the OTHER side: a rail click scrolls the document to its highlight; a document click scrolls the
  // rail to its card (and switches to its open/resolved tab). `source` keeps a document click from
  // scrolling the document out from under the just-opened thread. `threadPopover` is the thread opened
  // from a highlight, shown inside the document under its line.
  const [focused, setFocused] = useState<{ id: string; nonce: number; source: 'doc' | 'rail' } | null>(null);
  const [threadPopover, setThreadPopover] = useState<{ id: string; rect: DOMRect } | null>(null);
  const commentsBase = `/workspaces/${slug}/documents/${docId}`;
  const commentFilesPath = `${commentsBase}/attachments`;   // where the comment boxes upload files

  // All comment writes route through the ONE shared refetch, so the highlights, the mini-map and the
  // rail all update at once (issue: "comments don't reflect until refresh").
  const toggleResolveComment = useCallback(async (id: string) => {
    try { await apiFetch(`${commentsBase}/comments/${id}/resolve`, { method: 'PATCH' }); refetchComments(); }
    catch (e) { toast.error(e instanceof Error ? e.message : 'Failed to update comment'); }
  }, [commentsBase, refetchComments]);
  const reactComment = useCallback(async (id: string, emoji: string) => {
    try { await apiFetch(`${commentsBase}/comments/${id}/reactions`, { method: 'POST', body: JSON.stringify({ emoji }) }); refetchComments(); }
    catch (e) { toast.error(e instanceof Error ? e.message : 'Failed to react'); }
  }, [commentsBase, refetchComments]);
  const replyComment = useCallback(async (parentId: string, body: string, attachmentIds: string[] = []) => {
    try { await apiFetch(`${commentsBase}/comments`, { method: 'POST', body: JSON.stringify({ body, parent_comment_id: parentId, attachment_ids: attachmentIds }) }); refetchComments(); }
    catch (e) { toast.error(e instanceof Error ? e.message : 'Failed to reply'); throw e; }   // keep composer open on failure
  }, [commentsBase, refetchComments]);
  // Edit / delete your own comment. Both refetch so the rail, popover and highlights update together;
  // on failure they show why and rethrow so the edit box / confirm stays put.
  const editComment = useCallback(async (id: string, body: string) => {
    try { await apiFetch(`${commentsBase}/comments/${id}`, { method: 'PATCH', body: JSON.stringify({ body }) }); refetchComments(); }
    catch (e) { toast.error(e instanceof Error ? e.message : 'Failed to save comment'); throw e; }
  }, [commentsBase, refetchComments]);
  const deleteComment = useCallback(async (id: string) => {
    try {
      await apiFetch(`${commentsBase}/comments/${id}`, { method: 'DELETE' });
      setThreadPopover((p) => (p && p.id === id ? null : p));   // the thread is gone — close its bubble
      refetchComments(); toast.success('Comment deleted');
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Failed to delete comment'); throw e; }
  }, [commentsBase, refetchComments]);
  const addTopLevelComment = useCallback(async (body: string, attachmentIds: string[] = []) => {
    try { await apiFetch(`${commentsBase}/comments`, { method: 'POST', body: JSON.stringify({ body, revision_number: currentRevNumber, attachment_ids: attachmentIds }) }); refetchComments(); toast.success('Comment added'); }
    catch (e) { toast.error(e instanceof Error ? e.message : 'Failed to add comment'); throw e; }
  }, [commentsBase, refetchComments, currentRevNumber]);

  // Flash a thread's highlight in the document body, optionally scrolling it into view. Queried inside
  // the doc scroll container, so it targets the editor highlight (a <span data-thread>) / read <mark>.
  const flashDocThread = useCallback((id: string, scroll: boolean) => {
    if (typeof document === 'undefined') return;
    // A short timeout (not requestAnimationFrame) so it still fires when the tab is backgrounded /
    // not painting, and after any pending re-render has flushed the highlight into the DOM.
    window.setTimeout(() => {
      const el = scrollRef.current?.querySelector<HTMLElement>(`[data-thread="${id}"]`);
      if (!el) return;
      if (scroll) el.scrollIntoView({ block: 'center', behavior: 'smooth' });
      el.classList.add('doc-cmt--flash');
      window.setTimeout(() => el.classList.remove('doc-cmt--flash'), 1300);
    }, 0);
  }, []);
  // Only scroll the document when the reveal came FROM the rail; a document click already has it in view
  // (and scrolling would slide it away from the popover we just anchored to it).
  useEffect(() => { if (focused) flashDocThread(focused.id, focused.source === 'rail'); }, [focused, flashDocThread]);

  // From the rail: clicking a comment reveals where it lives in the document.
  const focusFromRail = useCallback((topId: string) => { setFocused({ id: topId, nonce: Date.now(), source: 'rail' }); }, []);
  // From the document: clicking a highlight pops its thread open right there AND reveals it in the rail.
  const onDocCommentClick = useCallback((id: string, rect: DOMRect) => {
    setRail('comments');
    setThreadPopover({ id, rect });
    setFocused({ id, nonce: Date.now(), source: 'doc' });
  }, []);

  const myCaps = participants?.me?.capabilities ?? [];
  const meName = participants?.me?.username ?? null;
  const commentOwner = useMemo<CommentOwner>(() => ({ meName, edit: editComment, remove: deleteComment }), [meName, editComment, deleteComment]);
  const canApprove = myCaps.includes('approve');       // human editor who can govern + doc in review
  const canComment = myCaps.includes('comment');       // any reader with access
  const canEdit = myCaps.includes('edit') || myCaps.includes('approve'); // may accept/reject suggestions
  // The thread opened from a highlight, shown inside the document under its line (see InlineThread).
  const inlineThread = useMemo(() => {
    if (!threadPopover) return null;
    const top = visibleComments.find((c) => c.id === threadPopover.id && !c.parent_comment_id);
    if (!top) return null;
    return {
      id: top.id,
      node: (
        <InlineThread top={top}
          childrenOf={(id) => visibleComments.filter((c) => c.parent_comment_id === id)}
          slug={slug} uploadPath={commentFilesPath} canComment={canComment}
          onClose={() => setThreadPopover(null)}
          onReply={replyComment} onReact={reactComment} onToggleResolve={toggleResolveComment} />
      ),
    };
  }, [threadPopover, visibleComments, slug, commentFilesPath, canComment, replyComment, reactComment, toggleResolveComment]);
  // Who can put the doc into review (open reviews for others / self). Editors + access managers.
  const canRequestReview = myCaps.includes('request_review') || myCaps.includes('edit') || myCaps.includes('manage_sharing');
  const onApprovalChanged = () => { refetchParticipants(); refetchReviews(); refetch(); };

  // — Direct editing (documentation.ai-style block editor). Autosave stages a working DRAFT (so we
  //   never mint a revision per keystroke); "Done" publishes it live (which refreshes the KB/agents),
  //   "Discard" drops the draft. Repo-bound specs write through the repo revision/publish endpoints;
  //   repo-less workspace docs through their workspace twins — same contract either way. —
  const [editing, setEditing] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const publishingRef = useRef(false);
  const [editorGeneration, setEditorGeneration] = useState(0);
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [hasUnpublished, setHasUnpublished] = useState(false);   // a draft is auto-saved but not yet published as a version
  const [pubOpen, setPubOpen] = useState(false);                 // the "Publish as version N?" confirm popover
  const [historyOpen, setHistoryOpen] = useState(false);
  const [proposalBusy, setProposalBusy] = useState<null | 'publish' | 'discard'>(null);   // banner Publish / Discard in flight
  const [discardAsk, setDiscardAsk] = useState(false);
  const [proposalOpen, setProposalOpen] = useState(false);       // the "See changes" diff of a draft someone else proposed         // History popover — the CHANGES made in each version (read-only diffs)
  const [versionOpen, setVersionOpen] = useState(false);         // Version pill popover — the version list (pick a past version to OPEN/preview)
  // Previewing a PAST version: its content is shown in the editor without minting anything. `viewingRev`
  // is the version number being previewed (null = on the live version); `viewingMd` is its content, fed
  // to the editor until the reader Publishes (adopts it as the next version) or goes back to current.
  const [viewingMd, setViewingMd] = useState<string | null>(null);
  // A ref twin so the publish/discard callbacks (defined above the early returns) can read the preview.
  const viewingRef = useRef<{ num: number; md: string } | null>(null);
  // Current revision number, in a ref so callbacks defined above the early returns can read it.
  const revNumRef = useRef<number | null>(null);
  revNumRef.current = doc?.current_revision?.revision_number ?? null;
  // The live published markdown — so onEditorChange can tell a real edit from the editor's on-mount
  // normalization pass (which re-emits identical content) and not stage an empty draft for it.
  const publishedMdRef = useRef('');
  publishedMdRef.current = (doc?.current_revision?.content_text ?? '').trim();
  const draftMdRef = useRef<string | null>(null);
  const hasDraftRef = useRef(false);
  // The latest markdown in the editor (edits and the opened-version content alike), so Publish adopts
  // exactly what's on screen when publishing a previewed version — not the version's original text.
  const editorMdRef = useRef<string | null>(null);
  const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const saveQueue = useRef<Promise<unknown>>(Promise.resolve());

  const editBasePath = useCallback(
    () => (doc?.owner && doc?.repo
      ? `/repos/${doc.owner}/${doc.repo}/documents/${docId}`
      : `/workspaces/${slug}/documents/${docId}`),
    [doc?.owner, doc?.repo, slug, docId],
  );

  // — Live co-editing (Word / Excel-style): everyone editing this document types at once and sees each
  //   other's cursors. On only while editing the current version (a past version you're previewing is
  //   yours alone). Off — or the live server unreachable — means single-person editing, as before. —
  const liveDoc = useLiveDoc(editing && viewingRev == null && doc ? editBasePath() : null);
  const liveRef = useRef(liveDoc);
  liveRef.current = liveDoc;
  const liveReady = liveDoc.ready;
  // Others save for you: only one person's editor (the leader) saves the shared text, so three people
  // editing don't each save every keystroke.
  const iSave = () => !liveRef.current.ready || (liveRef.current as { isLeader: () => boolean }).isLeader();
  const [liveReset, setLiveReset] = useState<string | null>(null);
  const lastSavedMdRef = useRef<string | null>(null);

  const saveDraft = useCallback((mdText: string) => {
    const baseNumber = viewingRef.current?.num ?? revNumRef.current ?? 0;
    setSaveState('saving');
    const pendingSave = saveQueue.current.catch(() => undefined).then(async () => {
      await apiFetch(`${editBasePath()}/revisions`, {
        method: 'POST',
        body: JSON.stringify({
          content_text: mdText,
          content_html: renderMarkdown(mdText),
          content_json: { type: 'doc', format: 'markdown', source: mdText },
          summary: 'Edited in the document editor',
          draft: true,
          base_revision_number: baseNumber,
        }),
      });
      hasDraftRef.current = true;
      lastSavedMdRef.current = mdText;
      setHasUnpublished(renderMarkdown(editorMdRef.current ?? mdText) !== renderMarkdown(publishedMdRef.current));
      setSaveState(editorMdRef.current === mdText ? 'saved' : 'saving');
    });
    saveQueue.current = pendingSave;
    return pendingSave.catch((error) => { setSaveState('error'); throw error; });
  }, [editBasePath]);

  const onEditorChange = useCallback((mdText: string) => {
    setLiveMd(mdText);
    editorMdRef.current = mdText;
    // Content identical to the published version isn't an edit — don't stage a draft or light up
    // Publish until something changed. Compare through `normalizeMd` so the editor's on-mount
    // re-serialization (trailing whitespace, callout marker reflow) doesn't read as a change and stage
    // a phantom draft the user never typed.
    if (renderMarkdown(mdText) === renderMarkdown(publishedMdRef.current)) {
      draftMdRef.current = mdText;
      setHasUnpublished(false);
      if (saveTimer.current) clearTimeout(saveTimer.current);
      // Persist undo-to-original too, so reopening cannot resurrect an older autosave.
      if (iSave()) saveTimer.current = setTimeout(() => { void saveDraft(mdText).catch(() => {}); }, 600);
      return;
    }
    draftMdRef.current = mdText;
    setHasUnpublished(true);
    if (saveTimer.current) clearTimeout(saveTimer.current);
    if (!iSave()) { setSaveState('saved'); return; }   // live: the leader saves the shared text for everyone
    setSaveState('saving');
    saveTimer.current = setTimeout(() => { void saveDraft(mdText).catch(() => {}); }, 600);
  }, [saveDraft]);

  // Live: when the person who was saving leaves, the next one takes over — and saves anything not yet saved.
  useEffect(() => {
    if (!liveReady || !iSave()) return;
    const md = editorMdRef.current;
    if (md != null && md !== lastSavedMdRef.current && renderMarkdown(md) !== renderMarkdown(publishedMdRef.current)) {
      void saveDraft(md).catch(() => {});
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [liveReady, liveDoc.peers.length]);

  // Publish the auto-saved draft as the NEXT numbered version, then keep editing on top of it (the doc
  // editor has no read-only mode — the user stays in the editor; reading lives in the listing/preview).
  // Auto-save handles persistence on the current version; this is the explicit "mint a version" action.
  const publishVersion = useCallback(async () => {
    if (publishingRef.current) return;
    publishingRef.current = true; setPublishing(true);
    setPubOpen(false);
    if (saveTimer.current) clearTimeout(saveTimer.current);
    try {
      // What to publish: when previewing a past version, exactly what's on screen (the version, plus
      // any edits made to it); otherwise the staged edits. Either way, Publish is the ONLY place that
      // opening a version can mint one.
      const pending = editorMdRef.current ?? draftMdRef.current ?? publishedMdRef.current;
      const wasPreviewing = viewingRef.current != null;
      // Adopting a version whose content is only cosmetically different from live (or an unchanged
      // preview) shouldn't mint a no-op version — drop the preview / any staged draft and stop.
      if (revNumRef.current !== 0 && renderMarkdown(pending) === renderMarkdown(publishedMdRef.current)) {
        await saveQueue.current;
        if (hasDraftRef.current) await apiFetch(`${editBasePath()}/draft`, { method: 'DELETE' });
        hasDraftRef.current = false; draftMdRef.current = null;
        viewingRef.current = null; setViewingRev(null); setViewingMd(null);
        setHasUnpublished(false); setSaveState('idle');
        if (pending != null) toast(wasPreviewing ? 'That version matches the current one — nothing to publish.' : 'No changes to publish.');
        refetch();
        return;
      }
      await saveDraft(pending);
      if (!hasDraftRef.current) return;   // nothing new to publish
      const published = await apiFetch<Revision>(`${editBasePath()}/publish`, { method: 'POST', body: JSON.stringify({}) });
      toast.success(`Published version ${published.revision_number}`);
      publishedMdRef.current = pending;
      hasDraftRef.current = false; draftMdRef.current = null;
      viewingRef.current = null; setViewingRev(null);   // the preview is now the live version
      setHasUnpublished(false); setSaveState('idle');
      // Keep the editor on what was just published until the new version has loaded. Clearing the
      // pinned content first briefly handed the editor the PREVIOUS live text (the refetch was still in
      // flight); the editor took it, autosave stored it as a fresh draft, and reopening the document
      // showed that old text — the edits looked lost until the next publish.
      try { await refetch(); } finally { setViewingMd(null); }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not publish this version');
      setSaveState('error');
    } finally {
      publishingRef.current = false; setPublishing(false);
    }
  }, [saveDraft, editBasePath, refetch]);

  // "Comment" from the EDITOR's bubble menu. Same endpoint and shape the read surface uses, plus
  // `revision_number` so a later reader can tell an outdated anchor from one that never matched.
  // The editor only offers the button when the selection exists verbatim in the published markdown,
  // so the anchor resolves once the draft is published.
  const addAnchoredComment = useCallback(async (anchor: string, body: string, attachmentIds: string[] = []) => {
    try {
      await apiFetch(`/workspaces/${slug}/documents/${docId}/comments`, {
        method: 'POST',
        body: JSON.stringify({
          body, anchor_text: anchor, attachment_ids: attachmentIds,
          revision_number: viewingRef.current?.num ?? revNumRef.current ?? null,
        }),
      });
      refetchComments();   // paint the new highlight + list it immediately (no refresh needed)
      toast.success('Comment added to the document');
      return true;
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to add comment');
      return false;   // tells the comment box to stay open with the draft
    }
  }, [slug, docId, refetchComments]);

  // OPEN a past version to view it — WITHOUT minting anything. We load its content into the editor as an
  // unpublished preview: if the reader just looks, nothing is created; if they edit and Publish (or hit
  // Publish to adopt it as-is), THAT publish mints the next version. This replaces the old immediate
  // `/revert`, which created a version the moment you clicked — so "switch just to look" now costs
  // nothing. Any half-written draft is dropped first so it can't bleed into the version being opened.
  const openVersion = useCallback(async (rev: { id: string; revision_number: number }) => {
    if (hasUnpublished) { toast('Publish or discard your draft before opening another version.'); return; }
    if (saveTimer.current) clearTimeout(saveTimer.current);
    try {
      await saveQueue.current;
      // Pull the chosen revision's markdown (workspace-scoped fetch — the twin History uses; works for
      // repo-bound docs too). No `/revert`, no server write: the version is only shown, not adopted.
      const r = await apiFetch<{ content_text?: string }>(`/workspaces/${slug}/documents/${docId}/revisions/${rev.id}`);
      const text = (r.content_text ?? '').trim();
      hasDraftRef.current = false; draftMdRef.current = null; editorMdRef.current = text; setHasUnpublished(false); setSaveState('idle');
      viewingRef.current = { num: rev.revision_number, md: text };
      setViewingRev(rev.revision_number);
      setViewingMd(text);
      setLiveMd(text);            // keep the outline / comment layer in step with what's shown
      setEditorGeneration((n) => n + 1);
      setEditing(true);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not open that version');
    }
  }, [editBasePath, slug, docId, hasUnpublished]);

  const discardEditing = useCallback(async () => {
    if (saveTimer.current) clearTimeout(saveTimer.current);
    try {
      await saveQueue.current.catch(() => undefined);
      if (hasDraftRef.current) await apiFetch(`${editBasePath()}/draft`, { method: 'DELETE' });
    } catch { toast.error('Could not discard the draft. Your edits are still here.'); return; }
    hasDraftRef.current = false; draftMdRef.current = null;
    const wasLive = liveRef.current.ready && viewingRef.current == null;
    viewingRef.current = null; setViewingRev(null); setViewingMd(null);   // leave any version preview → back to the live version
    editorMdRef.current = publishedMdRef.current;
    // Live: put everyone's shared text back to the published version; otherwise re-open the editor on it.
    if (wasLive) setLiveReset(publishedMdRef.current);
    else setEditorGeneration((n) => n + 1);
    setLiveMd(null); setSaveState('idle'); setHasUnpublished(false); refetch();
  }, [editBasePath, refetch]);

  // The proposed-revision banner (reading view): publish the draft as it stands, or throw it away —
  // no round-trip through the editor. Same endpoints the editor's Publish / Discard use.
  const publishProposal = useCallback(async () => {
    setProposalBusy('publish');
    try {
      const published = await apiFetch<Revision>(`${editBasePath()}/publish`, { method: 'POST', body: JSON.stringify({}) });
      toast.success(`Published version ${published.revision_number}`);
      hasDraftRef.current = false; draftMdRef.current = null;
      setProposalOpen(false);
      await refetch();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not publish the revision');
    } finally { setProposalBusy(null); }
  }, [editBasePath, refetch]);
  const discardProposal = useCallback(async () => {
    setProposalBusy('discard');
    try {
      await apiFetch(`${editBasePath()}/draft`, { method: 'DELETE' });
      toast('Revision discarded');
      hasDraftRef.current = false; draftMdRef.current = null;
      setDiscardAsk(false); setProposalOpen(false);
      await refetch();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not discard the revision');
    } finally { setProposalBusy(null); }
  }, [editBasePath, refetch]);

  // Load the editor with the doc's working draft (or its current version) and switch to editing.
  const enterEditing = useCallback(() => {
    if (!doc) return;
    setSaveState('idle');
    const draft = doc.draft_revision;
    const text = draft?.content_text ?? doc.current_revision?.content_text ?? '';
    editorMdRef.current = text;
    setLiveMd(text);
    if (draft) {
      hasDraftRef.current = true; draftMdRef.current = text;
      setHasUnpublished(renderMarkdown(text) !== renderMarkdown(publishedMdRef.current));
      setSaveState('saved');
      setViewingMd(text);
      if (draft.base_revision_number != null && draft.base_revision_number !== doc.current_revision?.revision_number) {
        viewingRef.current = { num: draft.base_revision_number, md: text };
        setViewingRev(draft.base_revision_number);
      }
    }
    setEditing(true);
  }, [doc]);

  // Open straight into edit mode (documentation.ai-style) — no separate "Edit" click. Enters editing
  // once the doc is loaded AND directly editable (same gate as the render, via the shared helper);
  // read-only docs (approved / locked / uploaded knowledge / no edit right) stay in reading view. The
  // ref makes it one-shot per document, so switching to Review isn't immediately undone.
  // EXCEPT for someone asked to review it (a pending review request): they open in the reading view,
  // where they can annotate text, mockups and diagrams and submit it all as one review.
  const autoEnteredRef = useRef<string | null>(null);
  useEffect(() => {
    if (autoEnteredRef.current === docId) return;
    if (!doc || !canEditDocDirectly(doc, reviews, myCaps)) return;
    if (reviewsLoading || participantsLoading) return;   // decide once we know whether I'm a reviewer
    autoEnteredRef.current = docId;
    if (hasPendingReviewFor(reviews, participants?.me?.username)) return;
    enterEditing();
  }, [doc, docId, reviews, myCaps, reviewsLoading, participantsLoading, participants, enterEditing]);

  // Deep link to a specific version (`?v=N`) — e.g. an issue that refers to the version it was linked
  // at. Editors land on that version as a preview (same as opening it from the version pill, so nothing
  // is minted); everyone else stays on the latest and is told which version the link refers to.
  const searchParams = useSearchParams();
  const wantedRev = searchParams?.get('v');
  const urlVersionRef = useRef<string | null>(null);
  useEffect(() => {
    if (!doc || wantedRev == null) return;
    const key = `${docId}:${wantedRev}`;
    if (urlVersionRef.current === key) return;
    urlVersionRef.current = key;
    const n = Number(wantedRev);
    const current = doc.current_revision?.revision_number;
    if (!Number.isInteger(n) || n === current) return;
    const rev = (doc as { revisions?: { id: string; revision_number: number; is_draft?: boolean }[] }).revisions
      ?.find((r) => r.revision_number === n && !r.is_draft);
    if (!rev) { toast(`Version ${n} of this document wasn't found — showing the latest.`); return; }
    if (canEditDocDirectly(doc, reviews, myCaps) && !hasUnpublished) void openVersion(rev);
    else toast(`This link refers to v${n}; you're viewing the latest (v${current}).`);
  }, [doc, wantedRev, docId, reviews, myCaps, hasUnpublished, openVersion]);
  // Safety net: never leave the editor open on a doc that turns out to be read-only (e.g. reviews load
  // and reveal it's approved after we optimistically entered edit).
  useEffect(() => {
    if (editing && doc && !canEditDocDirectly(doc, reviews, myCaps)) setEditing(false);
  }, [editing, doc, reviews, myCaps]);

  useEffect(() => () => {
    if (saveTimer.current) {
      clearTimeout(saveTimer.current);
      if (draftMdRef.current != null && !publishingRef.current) void saveDraft(draftMdRef.current).catch(() => {});
    }
  }, [saveDraft]);

  // Loading / error keep the header (the tab bar), so switching tabs doesn't make it jump while the next
  // document loads.
  const frame = (body: ReactNode) => (
    <div className="flex h-full min-h-0 flex-col bg-background">
      <div className={headerRow}>
        {hasTabs ? <DocumentTabsBar /> : (
          <Link href={`/workspaces/${slug}/docs`} className="text-[13px] text-muted-foreground hover:text-foreground">Documents</Link>
        )}
      </div>
      <div {...tabPanel} className="flex min-h-0 flex-1 items-center justify-center">{body}</div>
    </div>
  );
  if (loading && !doc) {
    return frame(<Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />);
  }
  if (error || !doc) {
    return frame(<span className="text-sm text-destructive">Couldn&apos;t load this document.</span>);
  }

  const md = doc.current_revision?.content_text?.trim();
  const html = doc.current_revision?.content_html?.trim();
  const readiness = doc.readiness ? (READINESS_LABEL[doc.readiness] ?? doc.readiness) : null;
  const revNum = doc.current_revision?.revision_number ?? 0;
  const isPreviewing = viewingRev != null;   // showing a PAST version (not the live one) in the editor
  // What the editor shows: the live revision normally; the previewed version's content while previewing
  // (until the reader edits + Publishes, or goes back to the current version).
  const editorValue = viewingMd ?? (md || '');
  const repoBound = !!(doc.owner && doc.repo);
  const folder = doc.folder_name;
  const reviewList: Review[] = Array.isArray(reviews) ? reviews : [];
  // Latest review per reviewer (the list is created_at desc) → their current standing.
  const latestByReviewer = new Map<string, string>();
  for (const rv of reviewList) if (!latestByReviewer.has(rv.reviewer_username)) latestByReviewer.set(rv.reviewer_username, rv.status);
  const requestedReviewers = [...latestByReviewer.keys()];
  const allApproved = requestedReviewers.length > 0 && requestedReviewers.every((n) => latestByReviewer.get(n) === 'approved');
  // "Approved & locked" — every requested reviewer approved (or the readiness gate marked it
  // agent-ready / locked). This is what flips the rail to the post-approval Readiness/Context/Runs tabs.
  const approved = allApproved || doc.readiness === 'agent_ready' || !!doc.is_locked;
  // Pre-approval the rail is always the AI chat; post-approval the tab picker takes over.
  const activeTab: Tab = approved ? tab : 'ai';
  // Direct block-editing is offered to editors while the doc is still open (not approved/locked).
  // Once approved & locked the body is read-only and change flows through suggestions/enhancements.
  // The block editor round-trips MARKDOWN. A legacy revision that only has stored HTML has no
  // markdown to load, so opening the editor on it would show a blank page and the autosave would
  // publish that emptiness over the document. Offer Edit only when there IS markdown (or the doc is
  // genuinely empty and we're starting from scratch).
  // An UPLOADED knowledge doc (parse_status set) is read-only reference material — the parsed source
  // file is the source of truth, and the Knowledge base is kept read-only by design (atlas #654). So
  // no inline editing on it, regardless of the caller's edit capability.
  const isUploadedKnowledge = !!doc.parse_status;
  const canEditDirect = canEditDocDirectly(doc, reviews, myCaps);
  // A saved draft revision the reader isn't editing — someone (often an agent) proposed it.
  const proposed = !editing && doc?.draft_revision?.content_text != null ? doc.draft_revision : null;   // shared gate (mirrors `approved` above)

  // Status pills (stage + progress, lock, knowledge). Always in the fixed toolbar under the tab bar —
  // while editing and while reading (approved / locked / in progress) alike.
  const statusPills = (
    <>
      {doc.stage
        ? <StageControl slug={slug} docId={docId} stage={doc.stage} onChanged={() => { refetch(); }} />
        : readiness && <span className={`pill ${readinessPill(doc.readiness)}`}><span className="dot" />{readiness}</span>}
      {doc.is_locked && <span className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[11px] text-muted-foreground"><Lock className="h-3 w-3" /> Locked</span>}
      {isUploadedKnowledge && <span className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[11px] text-muted-foreground"><BookOpen className="h-3 w-3" /> Knowledge · read-only</span>}
    </>
  );

  // The Assistant / Comments side bar — a slim vertical strip on the right edge, always visible. Each
  // tab (icon + vertical label) opens its panel beside it; clicking the open one collapses the panel
  // back into the strip, so the panels are never gone from the UI, just tucked away.
  const commentsLabel = openCommentCount > 0
    ? `Comments · ${openCommentCount} unresolved`
    : 'Comments';
  const sideTab = (key: 'ai' | 'comments', Icon: typeof Sparkles, text: string, label: string, badge?: number) => {
    const on = rail === key;
    return (
      <button type="button" aria-pressed={on} aria-controls={on ? 'doc-side-panel' : undefined} aria-label={label}
        title={on ? `Hide ${text.toLowerCase()}` : text}
        onClick={() => toggleRail(key)}
        className={cn(
          'relative flex w-full flex-col items-center gap-2 py-3 outline-none transition-colors focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
          on ? 'bg-accent text-primary dark:text-accent-foreground before:absolute before:inset-y-2 before:left-0 before:w-0.5 before:rounded-full before:bg-primary'
             : 'text-muted-foreground hover:bg-muted hover:text-foreground',
        )}>
        <span className="relative">
          <Icon aria-hidden className="h-4 w-4" />
          {!!badge && badge > 0 && (
            <span aria-hidden className="absolute -right-2 -top-2 inline-flex h-[14px] min-w-[14px] items-center justify-center rounded-full bg-amber-700 px-[3px] text-[9px] font-bold tabular-nums text-white ring-2 ring-card">
              {badge > 9 ? '9+' : badge}
            </span>
          )}
        </span>
        <span aria-hidden className="text-[12px] font-medium tracking-wide [writing-mode:vertical-rl]">{text}</span>
      </button>
    );
  };
  const sideBar = (
    <nav aria-label="Side panels" className="flex w-10 shrink-0 flex-col border-l border-border bg-card pt-1">
      {sideTab('ai', Sparkles, 'Assistant', 'Assistant')}
      <span aria-hidden className="mx-2 my-1 h-px shrink-0 bg-border" />
      {sideTab('comments', MessageSquare, 'Comments', commentsLabel, openCommentCount)}
    </nav>
  );

  // Auto-save status — belongs to THIS document, so it rides in the doc's edit toolbar (only shown
  // while editing) rather than the global top bar.
  // Save status as a small inset-well chip (✓ Saved · spinner Saving… · ⚠ Save failed). The live region
  // stays mounted so screen readers hear each change; the chip only shows once there's something to say.
  const saveLabel = saveState === 'saving' ? 'Saving…' : saveState === 'saved' ? 'Saved' : saveState === 'error' ? 'Save failed' : '';
  const saveIndicator = liveReady ? (
    // Live: one pill for "connected and saved" (or the save in flight), or "offline — will sync".
    <span className="inline-flex min-w-[52px] items-center gap-3" aria-live="polite">
      {liveDoc.status === 'offline' ? (
        <span className="inset-well inline-flex h-6 items-center gap-1.5 rounded-full pl-2 pr-2.5 text-[12px] font-medium text-amber-800 dark:text-amber-300">
          <span aria-hidden className="h-[7px] w-[7px] rounded-full bg-amber-500" />
          Offline — your changes sync when you reconnect
        </span>
      ) : (
        <span className="inset-well inline-flex h-6 items-center gap-1.5 rounded-full pl-2 pr-2.5 text-[12px] font-medium text-foreground">
          <span aria-hidden className="h-[7px] w-[7px] rounded-full bg-green-600 shadow-[0_0_0_3px_rgb(22_163_74/0.2)]" />
          {saveState === 'error' ? 'Live · save failed' : saveState === 'saving' ? 'Live · saving…' : 'Live · saved'}
        </span>
      )}
      <LivePresence live={liveDoc} />
    </span>
  ) : (
    <span className="inline-flex min-w-[52px]" aria-live="polite">
      {saveLabel && (
        <span className={cn('inset-well inline-flex h-6 items-center gap-1.5 rounded-full pl-2 pr-2.5 text-[12px] font-medium',
          saveState === 'error' ? 'text-red-700 dark:text-red-400' : 'text-foreground')}>
          {saveState === 'saving' ? <Loader2 aria-hidden className="h-3 w-3 animate-spin text-muted-foreground" />
            : saveState === 'error' ? <AlertTriangle aria-hidden className="h-3 w-3" />
            : <CheckCircle2 aria-hidden className="h-3 w-3 text-green-700 dark:text-success" />}
          {saveLabel}
        </span>
      )}
    </span>
  );

  // The version pill (top bar, both modes) opens the version list — the published snapshots (one per
  // Publish); pick a past one to OPEN it (preview it in the editor). Opening never mints a version; only
  // Publishing does. This is NOT History: it's "which version am I on / open another version".
  const versionPill = revNum != null ? (
    <Popover open={versionOpen} onOpenChange={setVersionOpen}>
      <PopoverTrigger asChild>
        <button type="button" title={isPreviewing ? `Previewing v${viewingRev} — open another version` : 'Open a version'}
          className={cn(SEGMENT, 'gap-1.5 px-2.5 text-[12px]',
            isPreviewing ? 'bg-warning/10 hover:bg-warning/15' : approved ? 'bg-success/10 hover:bg-success/15' : 'inset-well-item')}>
          {isPreviewing ? <Eye className="h-3 w-3 text-warning" /> : approved && <Lock className="h-3 w-3 text-success" />}
          <span className="font-mono font-semibold">v{isPreviewing ? viewingRev : revNum}</span>
          <span className={isPreviewing ? 'text-warning' : approved ? 'text-success' : 'text-foreground/70'}>{isPreviewing ? 'viewing' : approved ? 'approved' : (doc.stage?.name ?? readiness ?? 'draft')}</span>
          <LabelChips labels={(doc.revisions ?? []).find((r) => r.revision_number === (isPreviewing ? viewingRev : revNum))?.labels} />
          <ChevronDown className="h-3 w-3 opacity-50" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" sideOffset={6} className="w-[320px] p-0">
        <VersionSwitcher slug={slug} docId={docId} currentRev={revNum} viewingRev={viewingRev} canOpen={canEditDirect && !hasUnpublished && !publishing}
          onLabelsChanged={() => { refetch(); }}
          onOpen={(rev) => { void openVersion(rev).then(() => setVersionOpen(false)); }}
          onBackToCurrent={() => { void discardEditing(); setVersionOpen(false); }} />
      </PopoverContent>
    </Popover>
  ) : null;

  // History — the CHANGES made in each version (who / when / why + the line diff). Read-only: switching
  // versions lives on the version pill, not here. Document state, so while editing it rides in the doc's
  // edit toolbar (beside the rail toggle); in read mode (no toolbar) it stays in the top bar.
  const historyControl = (kind: 'toolbar' | 'segment') => revNum > 0 ? (
    <Popover open={historyOpen} onOpenChange={setHistoryOpen}>
      <PopoverTrigger asChild>
        {kind === 'toolbar' ? (
          <Button variant="outline" size="sm" className="h-7 gap-1.5 px-2.5 text-[12px]" title="What changed in each version">
            <History className="h-3.5 w-3.5" /> History
          </Button>
        ) : (
          <button type="button" title="What changed in each version" className={cn(SEGMENT, 'inset-well-item gap-1.5 px-2.5 text-[12px] font-medium text-foreground/70')}>
            <History aria-hidden className="h-3.5 w-3.5" /> History
          </button>
        )}
      </PopoverTrigger>
      <PopoverContent align="end" sideOffset={6} className="w-[560px] max-w-[calc(100vw-2rem)] p-0">
        <DocumentHistory slug={slug} docId={docId} viewingRev={viewingRev}
          workingDraft={hasUnpublished ? { text: liveMd ?? '', base: viewingRev ?? revNum } : null} />
      </PopoverContent>
    </Popover>
  ) : null;

  return (
    <CommentOwnerContext.Provider value={commentOwner}>
    <div className="flex h-full min-h-0 flex-col bg-background">
      {/* Header: the Documents tab bar (or, outside the Documents section, the breadcrumb) on the left;
          this document's controls on the right. */}
      <div className={headerRow}>
        {hasTabs ? <DocumentTabsBar /> : (
          <>
            <Link href={`/workspaces/${slug}/docs`} className="text-[13px] text-muted-foreground hover:text-foreground">Documents</Link>
            {folder && (<><ChevronRight className="h-3.5 w-3.5 text-border" /><span className="text-[13px] text-muted-foreground">{folder}</span></>)}
            <ChevronRight className="h-3.5 w-3.5 text-border" />
            <span className="min-w-0 truncate text-[13.5px] font-semibold">{doc.title || 'Untitled'}</span>
          </>
        )}
        <div className="ml-auto flex shrink-0 items-center">
          {/* Everything for this document in ONE inset well, read left to right: the people it's shared
              with (click for Request review / Approve) · the version (click to open another) · History
              while reading (in edit mode it lives in the doc toolbar) · Discard (only with unpublished
              edits) · Share · Publish. Auto-save stages a working draft on the current version; Publish
              mints the next numbered version and keeps you editing. */}
          <div className="inset-well inline-flex h-8 items-center gap-0.5 rounded-[10px] p-0.5" role="group" aria-label="Document actions">
            <DocPeopleBar
              slug={slug} docId={docId}
              participants={participants} reviews={reviewList} meName={meName}
              canApprove={canApprove} canRequestReview={canRequestReview} approved={approved} revNum={revNum}
              onApprovalChanged={onApprovalChanged}
              inWell
            />
            {versionPill}
            {!editing && historyControl('segment')}
            {(versionPill || (!editing && revNum > 0)) && <span aria-hidden className="mx-1 h-4 w-px shrink-0 bg-foreground/15" />}
            {/* Discard and Share — icons only; each tooltip is also the button's accessible name. */}
            <TooltipProvider delayDuration={200}>
              {editing && hasUnpublished && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button type="button" disabled={publishing} onClick={discardEditing} aria-label="Discard unpublished changes"
                      className={cn(SEGMENT, 'inset-well-item w-[30px] justify-center text-foreground')}>
                      <RotateCcw aria-hidden className="h-4 w-4" />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom">Discard unpublished changes</TooltipContent>
                </Tooltip>
              )}
              <Tooltip>
                <TooltipTrigger asChild>
                  <button type="button" aria-label="Share" onClick={() => setShareOpen(true)}
                    className={cn(SEGMENT, 'inset-well-item w-[30px] justify-center text-foreground')}>
                    <Share2 aria-hidden className="h-4 w-4" />
                  </button>
                </TooltipTrigger>
                <TooltipContent side="bottom">Share</TooltipContent>
              </Tooltip>
              {/* Review ↔ Edit: the reading view is where comments on text, mockups and diagrams
                  are made and sent as one review; the editor is for changing the text. */}
              {canEditDirect && (editing ? (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button type="button" aria-label="Switch to review" disabled={publishing || hasUnpublished || isPreviewing}
                      onClick={() => setEditing(false)}
                      className={cn(SEGMENT, 'inset-well-item gap-1.5 px-2.5 text-[12.5px] font-medium text-foreground disabled:opacity-50')}>
                      <MessageSquare aria-hidden className="h-4 w-4" /> Review
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom">
                    {hasUnpublished || isPreviewing ? 'Publish or discard your changes first' : 'Read and comment: annotate text, mockups and diagrams'}
                  </TooltipContent>
                </Tooltip>
              ) : (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button type="button" aria-label="Switch to editing" onClick={enterEditing}
                      className={cn(SEGMENT, 'inset-well-item gap-1.5 px-2.5 text-[12.5px] font-medium text-foreground')}>
                      <PencilLine aria-hidden className="h-4 w-4" /> Edit
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom">Edit the document</TooltipContent>
                </Tooltip>
              ))}
            </TooltipProvider>
            {editing && (
              <Popover open={pubOpen} onOpenChange={setPubOpen}>
                <PopoverTrigger asChild>
                  <button type="button" disabled={publishing || (!hasUnpublished && !isPreviewing && revNum > 0)}
                    title={(hasUnpublished || isPreviewing || revNum === 0) ? undefined : 'No new changes to publish'}
                    className={cn(SEGMENT, 'gap-1.5 bg-primary px-3 text-[12.5px] font-semibold text-primary-foreground shadow-[0_1px_2px_rgba(16,18,29,0.18)] hover:bg-primary/90')}>
                    <Upload aria-hidden className="h-3.5 w-3.5" /> Publish
                  </button>
                </PopoverTrigger>
                <PopoverContent align="end" sideOffset={6} className="w-[280px] p-3.5">
                  <p className="text-[13px] font-semibold text-foreground">Publish as version {(revNum ?? 0) + 1}?</p>
                  <p className="mt-1 text-[12px] leading-[17px] text-muted-foreground">
                    {isPreviewing
                      ? `Creates version ${(revNum ?? 0) + 1} from version ${viewingRev}${hasUnpublished ? ' with your edits' : ''} and makes it the current version.`
                      : `Creates version ${(revNum ?? 0) + 1} from your current draft. You'll keep editing — new changes auto-save as a draft on it.`}
                  </p>
                  <div className="mt-3 flex justify-end gap-2">
                    <Button variant="ghost" size="sm" className="h-7 px-2.5" onClick={() => setPubOpen(false)}>Cancel</Button>
                    <Button size="sm" className="h-7 px-3" disabled={publishing} onClick={publishVersion}>Publish v{(revNum ?? 0) + 1}</Button>
                  </div>
                </PopoverContent>
              </Popover>
            )}
          </div>
        </div>
      </div>

      <WorkspaceShareDialog
        slug={slug}
        target={shareOpen ? { kind: 'document', id: docId, title: doc.title || 'Untitled' } : null}
        onClose={() => setShareOpen(false)}
      />

      <div {...tabPanel} className="flex min-h-0 flex-1">
        {/* Document side — a fixed edit toolbar pinned above the scrolling document canvas. */}
        <div className="flex min-w-0 flex-1 flex-col">
          {/* Fixed toolbar — stays put while the doc scrolls (it's a sibling ABOVE the scroll
              container, not inside it). Editing: save status (Saving… / Saved) at its left end, History
              and the stage at its right end. Reading (approved, locked, in progress …): the same row with
              the stage and its progress dots + Locked, so the status sits in one place in every state
              (History is in the header's group then). The Assistant / Comments toggles live in the side
              bar on the right. */}
          {(editing || !!doc.stage || !!readiness || !!doc.is_locked || isUploadedKnowledge) && (
            // bg-card: the same colour as the open tab above, so the tab flows into this bar (Chrome-style).
            <div className={cn('flex shrink-0 items-center border-b border-border bg-card px-4', PANEL_HEADER_H)}>
              <div className="flex min-h-7 w-full items-center gap-3">
                {editing && saveIndicator}
                <div className="ml-auto flex min-w-0 items-center gap-2">
                  {editing && historyControl('toolbar')}
                  {statusPills}
                </div>
              </div>
            </div>
          )}
          {/* Document body — a card on the canvas, with comments rendered on the document itself. The card
              takes the full width of the canvas (up to 1440px) and at least its full height, so the page
              isn't a narrow column floating in empty space. */}
          {/* Less space above when the slim "All approvals in" bar leads the page. */}
          <div ref={scrollRef} className={cn('min-w-0 flex-1 overflow-y-auto px-4 pb-4', approved && !isPreviewing ? 'pt-2.5' : 'pt-4')}>
          <div className="mx-auto flex min-h-full max-w-[1440px] gap-3">
            {/* Section + citations mini-map (hidden on narrow viewports), vertically centred in the viewport. */}
            <div className="hidden shrink-0 sm:block" style={{ width: 52 }}>
              <OutlineRailDock containerRef={scrollRef} items={outline} />
            </div>
            <div className="flex min-w-0 flex-1 flex-col">
            {/* A proposed revision (e.g. an agent applying a review with update_document(draft=True)) isn't
                live yet: the reader sees the current version, so say there's a draft and show its diff. */}
            {proposed && (
              <div className="mb-4 flex items-center gap-3 rounded-[13px] border border-primary/40 bg-primary/10 px-4 py-3" data-proposed-revision>
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary/20 text-primary"><Sparkles className="h-4 w-4" /></span>
                <div className="min-w-0 flex-1">
                  <p className="text-[13px] font-semibold leading-[18px] text-foreground">
                    {proposed.editor_username || 'Someone'} proposed a revision
                  </p>
                  <p className="truncate text-[12px] leading-[17px] text-muted-foreground">
                    {proposed.summary || 'Not published yet: you are reading the current version.'}
                  </p>
                </div>
                <Popover open={proposalOpen} onOpenChange={setProposalOpen}>
                  <PopoverTrigger asChild>
                    <Button variant="outline" size="sm" className="h-8 shrink-0 gap-1.5 bg-card px-3">
                      <History aria-hidden className="h-3.5 w-3.5" /> See changes
                    </Button>
                  </PopoverTrigger>
                  <PopoverContent align="end" sideOffset={6} className="w-[560px] max-w-[calc(100vw-2rem)] p-0">
                    <DocumentHistory slug={slug} docId={docId}
                      workingDraft={{ text: proposed.content_text ?? '', base: proposed.base_revision_number ?? revNum,
                        author: proposed.editor_username, summary: proposed.summary }} />
                  </PopoverContent>
                </Popover>
                {canEditDirect && (
                  <>
                    <Button variant="ghost" size="sm" className="h-8 shrink-0 gap-1.5 px-2.5" onClick={enterEditing}
                      disabled={proposalBusy != null} title="Open the proposed revision in the editor to change it before publishing">
                      <PencilLine aria-hidden className="h-3.5 w-3.5" /> Edit
                    </Button>
                    <Popover open={discardAsk} onOpenChange={setDiscardAsk}>
                      <PopoverTrigger asChild>
                        <Button variant="ghost" size="sm" className="h-8 shrink-0 px-2.5 text-muted-foreground hover:text-destructive"
                          disabled={proposalBusy != null} data-proposal-discard>
                          {proposalBusy === 'discard' ? <Loader2 aria-hidden className="h-3.5 w-3.5 animate-spin" /> : 'Discard'}
                        </Button>
                      </PopoverTrigger>
                      <PopoverContent align="end" sideOffset={6} className="w-72 p-3">
                        <p className="text-[13px] font-semibold">Discard this revision?</p>
                        <p className="mt-1 text-[12px] text-muted-foreground">
                          {proposed.editor_username ? `${proposed.editor_username}\u2019s` : 'The'} proposed changes are deleted. The current version stays as it is.
                        </p>
                        <div className="mt-3 flex justify-end gap-2">
                          <Button variant="outline" size="sm" className="h-7" onClick={() => setDiscardAsk(false)}>Keep it</Button>
                          <Button variant="destructive" size="sm" className="h-7" onClick={() => void discardProposal()}
                            disabled={proposalBusy != null} data-proposal-discard-confirm>Discard</Button>
                        </div>
                      </PopoverContent>
                    </Popover>
                    <Button size="sm" className="h-8 shrink-0 gap-1.5 px-3" onClick={() => void publishProposal()}
                      disabled={proposalBusy != null} data-proposal-publish
                      title="Publish the proposed revision as the next version">
                      {proposalBusy === 'publish' ? <Loader2 aria-hidden className="h-3.5 w-3.5 animate-spin" /> : <Check aria-hidden className="h-3.5 w-3.5" />} Publish
                    </Button>
                  </>
                )}
              </div>
            )}
            {/* Previewing a past version — you're looking at it, nothing's been changed. Edit + Publish
                to adopt it as a new version, or go back to the current one. */}
            {isPreviewing && (
              <div className="mb-4 flex items-center gap-3 rounded-[13px] border border-warning/40 bg-warning/10 px-4 py-3">
                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-warning/20 text-warning"><Eye className="h-4 w-4" /></span>
                <div className="min-w-0 flex-1">
                  <p className="text-[13px] font-semibold leading-[18px] text-foreground">
                    You&apos;re viewing version {viewingRev}{revNum != null ? ` — not the current version (v${revNum})` : ''}
                  </p>
                  <p className="text-[12px] leading-[17px] text-muted-foreground">
                    Nothing has changed. Edit and Publish to save it as a new version, or go back to the current one.
                  </p>
                </div>
                <Button variant="outline" size="sm"
                  className="h-8 shrink-0 gap-1.5 border-warning/50 bg-card px-3 text-foreground hover:bg-warning/10"
                  onClick={() => void discardEditing()}>
                  <ArrowLeft className="h-3.5 w-3.5" /> Back to current{revNum != null ? ` (v${revNum})` : ''}
                </Button>
              </div>
            )}
            {approved && (
              <div className="mb-2.5 flex items-center gap-2.5 rounded-[11px] border border-success/30 bg-success/10 px-3.5 py-1.5">
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-success text-white"><CheckCircle2 className="h-3 w-3" /></span>
                <span className="min-w-0 flex-1 text-[12.5px] leading-[18px] text-green-800 dark:text-success">
                  <span className="font-semibold">All approvals in{revNum != null ? ` — v${revNum} is locked.` : '.'}</span>{' '}
                  Comments are archived; the readiness report tracks what happens next.
                </span>
                <button onClick={() => showRailTab('readiness')} className="flex shrink-0 items-center gap-1.5 text-[12.5px] font-semibold text-green-800 hover:underline dark:text-success">
                  Next steps <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
            <div className="flex-1 rounded-[16px] border border-border bg-card px-10 py-9 shadow-panel">
              <EditableTitle title={doc.title || 'Untitled'} editBasePath={editBasePath()}
                canEdit={canEditDirect}
                onRenamed={() => { refetch(); void qc.invalidateQueries({ queryKey: ['ws-docs', slug] }); }} />
              {/* Editing → the documentation.ai-style block editor (click anywhere, "/" for blocks, a
                  bubble menu on selection, a "+" handle per line). Reading → comments render inline ON
                  the doc, a pending change shows as an Approve/Reject diff card, and selecting text
                  offers Add comment / Add to chat. Both keep the content as markdown, so agents keep working. */}
              {editing ? (
                <RichDocumentEditor
                  key={`${docId}:${editorGeneration}:${liveReady ? 'live' : 'solo'}`}
                  value={editorValue} editable={!publishing && liveDoc.status !== 'connecting'} autofocus onChange={onEditorChange}
                  live={liveReady ? (liveDoc as Parameters<typeof RichDocumentEditor>[0]['live']) : undefined}
                  liveReset={liveReset} onLiveResetDone={() => setLiveReset(null)}
                  slug={slug} commentUploadPath={commentFilesPath}
                  canComment={canComment}
                  comments={commentAnchors}
                  onCommentClick={onDocCommentClick}
                  inlineThread={inlineThread}
                  onAddComment={addAnchoredComment}
                  onAddToChat={(quote) => { showRailTab('ai'); setChatSeed({ text: quote, nonce: Date.now() }); }}
                />
              ) : md ? (
                <DocumentReadingSurface
                  slug={slug} docId={docId} md={md}
                  canComment={canComment} canEdit={canEdit} readOnly={approved}
                  revisionNumber={currentRevNumber}
                  onDocChanged={refetch}
                  onCommentsChanged={refetchComments}
                  onAddToChat={(quote) => { showRailTab('ai'); setChatSeed({ text: quote, nonce: Date.now() }); }}
                />
              ) : html ? (
                <article className="prose prose-sm max-w-none dark:prose-invert" dangerouslySetInnerHTML={{ __html: html }} />
              ) : canEditDirect ? (
                <button type="button" onClick={() => setEditing(true)} className="w-full py-10 text-left text-sm text-muted-foreground hover:text-foreground">
                  This document is empty. Click to start writing, or press <kbd className="rounded border border-border bg-muted px-1">/</kbd> for blocks.
                </button>
              ) : (
                <p className="py-10 text-sm text-muted-foreground">This document has no content yet.</p>
              )}
            </div>
            {!approved && canComment && !editing && (
              <p className="mt-3 flex items-center gap-1.5 px-1 text-[12px] text-muted-foreground">
                <MessageSquare className="h-3.5 w-3.5" /> Highlight any text to add a comment or send it to chat.
              </p>
            )}
            </div>
          </div>
        </div>
        </div>

        {/* Right side panel — closed by default. Comments, or the AI chat (pre-approval) / tabbed
            workspace (once locked), as toggled from the doc toolbar. */}
        {rail && (
        <aside id="doc-side-panel" aria-label={rail === 'comments' ? 'Comments' : 'Assistant'}
          className="relative flex shrink-0 flex-col overflow-hidden border-l border-border bg-card" style={{ width: panelWidth.width }}>
          <PanelResizeHandle width={panelWidth.width} onWidth={panelWidth.setWidth} onReset={panelWidth.reset} min={panelWidth.min}
            label={rail === 'comments' ? 'Resize the comments panel' : 'Resize the assistant panel'} />
          {rail === 'comments' ? (
            <>
              <div className={cn('flex shrink-0 items-center gap-2 border-b border-border px-3.5', PANEL_HEADER_H)}>
                <MessageSquare className="h-4 w-4 text-muted-foreground" />
                <span className="text-[13px] font-semibold">Comments</span>
                {openCommentCount > 0 && (
                  <span className="ml-1 inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-warning/20 px-1 text-[10px] font-bold tabular-nums text-warning">{openCommentCount}</span>
                )}
                {/* Comments are scoped to the version you're on (they belong to their own version). */}
                {revNum != null && (
                  <span className="ml-auto font-mono text-[11px] text-muted-foreground" title="Comments belong to this version">on v{revNum}</span>
                )}
              </div>
              <div className="min-h-0 flex-1 overflow-y-auto p-3">
                <CommentsList slug={slug} uploadPath={commentFilesPath} canComment={canComment}
                  comments={visibleComments} everyComment={commentList}
                  onReply={replyComment} onReact={reactComment}
                  onToggleResolve={toggleResolveComment} onAddTopLevel={addTopLevelComment}
                  focus={focused} onFocusComment={focusFromRail} />
              </div>
            </>
          ) : (
          <>
          {approved && (
            // Horizontally-scrollable tab strip — the post-approval workspace, now the single home for
            // every artifact tab the Builder Canvas used to carry.
            <div className="flex shrink-0 gap-0.5 overflow-x-auto border-b border-border p-2">
              <RailTab active={activeTab === 'ai'} onClick={() => setTab('ai')} icon={Sparkles}>AI chat</RailTab>
              <RailTab active={activeTab === 'readiness'} onClick={() => setTab('readiness')} icon={Radar}>Readiness</RailTab>
              <RailTab active={activeTab === 'enhancements'} onClick={() => setTab('enhancements')} icon={GitPullRequestArrow}>Enhancements</RailTab>
              <RailTab active={activeTab === 'context'} onClick={() => setTab('context')} icon={Network}>Context</RailTab>
              <RailTab active={activeTab === 'runs'} onClick={() => setTab('runs')} icon={Activity}>Runs</RailTab>
              <RailTab active={activeTab === 'plan'} onClick={() => setTab('plan')} icon={LayoutGrid}>Plan</RailTab>
              <RailTab active={activeTab === 'decisions'} onClick={() => setTab('decisions')} icon={ScrollText}>Decisions</RailTab>
              <RailTab active={activeTab === 'preview'} onClick={() => setTab('preview')} icon={Monitor}>Preview</RailTab>
              <RailTab active={activeTab === 'details'} onClick={() => setTab('details')} icon={SlidersHorizontal}>Details</RailTab>
              <RailTab active={activeTab === 'approvals'} onClick={() => setTab('approvals')} icon={ShieldCheck}>Approvals</RailTab>
            </div>
          )}

          {activeTab === 'ai' ? (
            // The embedded chat sizes itself with `h-full`; give it an explicitly-sized box so that
            // resolves through the flex chain (otherwise the composer floats mid-rail).
            <div className="relative min-h-0 flex-1">
              <div className="absolute inset-0 flex flex-col overflow-hidden">
                <DocAiChat slug={slug} doc={doc} docId={docId} onApplied={() => refetch()} seedReference={chatSeed} />
              </div>
            </div>
          ) : (
            <div className="min-h-0 flex-1 overflow-y-auto p-3">
              {activeTab === 'readiness' && <ReadinessRail slug={slug} docId={docId} revNum={revNum} />}
              {/* Change requests against the master copy, and the master's own provenance. The document
                  body must refetch when one is merged — accepting writes a new current revision. */}
              {activeTab === 'enhancements' && (
                <EnhancementsPanel slug={slug} docId={docId} canDecide={canEdit}
                                   meUsername={meName} onMasterChanged={refetch} />
              )}
              {activeTab === 'context' && (repoBound
                ? <BuilderContext owner={doc.owner!} repo={doc.repo!} docId={docId} />
                : <RailEmpty icon={Network} text="No grounding sources are recorded for this document." />)}
              {activeTab === 'runs' && (repoBound
                ? <BuilderRuns owner={doc.owner!} repo={doc.repo!} docId={docId} />
                : <RailEmpty icon={Activity} text="No agent runs are attached to this document yet." />)}
              {activeTab === 'plan' && (repoBound
                ? <BuilderResume owner={doc.owner!} repo={doc.repo!} docId={docId} onSelectSpec={() => {}} />
                : <RailEmpty icon={LayoutGrid} text="Planning (decompose into an epic + stories) is available for repo-bound specs." />)}
              {activeTab === 'decisions' && (repoBound
                ? <BuilderDecisions owner={doc.owner!} repo={doc.repo!} docId={docId} />
                : <RailEmpty icon={ScrollText} text="Decision records are available for repo-bound specs." />)}
              {activeTab === 'preview' && <SpecPreviewPane docId={docId} />}
              {activeTab === 'details' && (
                <div className="space-y-3">
                  <SpecParticipantsPanel docId={docId}
                    {...(repoBound ? { owner: doc.owner!, repo: doc.repo! } : { slug, title: doc.title || 'Untitled' })} />
                  {repoBound ? (
                    <>
                      <DocumentPropertiesPanel owner={doc.owner!} repo={doc.repo!} docId={docId} />
                      <AcAttributionPanel owner={doc.owner!} repo={doc.repo!} docId={docId} />
                      <DocumentGovernancePanel owner={doc.owner!} repo={doc.repo!} docId={docId} />
                    </>
                  ) : (
                    <RailEmpty icon={SlidersHorizontal} text="Properties, AC attribution, and retention / legal hold are available for repo-bound specs." />
                  )}
                </div>
              )}
              {activeTab === 'approvals' && <ApprovalJourney slug={slug} docId={docId} />}
            </div>
          )}
          </>
          )}
        </aside>
        )}
        {sideBar}
      </div>

    </div>
    </CommentOwnerContext.Provider>
  );
}

// The header people bar — avatars of everyone the document is shared with, each with a comment-count
// badge and a review status (a green ✓ once they approve, an amber clock while pending), plus a
// click-through popover with the full review status and the controls: Request review (opens the
// picker — leave it empty and you become the sole approver) and Approve / Request changes.
function DocPeopleBar({
  slug, docId, participants, reviews, meName, canApprove, canRequestReview, approved, revNum, onApprovalChanged, inWell = false,
}: {
  slug: string; docId: string; participants?: ParticipantsResp | null;
  reviews: Review[]; meName: string | null;
  canApprove: boolean; canRequestReview: boolean; approved: boolean; revNum?: number;
  onApprovalChanged: () => void;
  /** Rendered inside the header's inset well: compact avatars / a flat Request-review item, then a divider. */
  inWell?: boolean;
}) {
  const { data: comments } = useApi<DocComment[]>(`/workspaces/${slug}/documents/${docId}/comments`);
  const [open, setOpen] = useState(false);
  const [requestOpen, setRequestOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  // Latest review per reviewer (the list is created_at desc).
  const latest = new Map<string, string>();
  for (const rv of reviews) if (!latest.has(rv.reviewer_username)) latest.set(rv.reviewer_username, rv.status);
  const requested = [...latest.keys()];
  const approvedCount = requested.filter((n) => latest.get(n) === 'approved').length;
  const inReview = requested.length > 0 && !approved;

  // People = human participants + anyone with a review + me (deduped). Agents never approve.
  const humans = (participants?.participants ?? []).filter((p) => p.type !== 'agent').map((p) => p.username);
  const names: string[] = [];
  if (meName) names.push(meName);
  for (const n of [...humans, ...requested]) if (!names.includes(n)) names.push(n);

  const commentCount = (u: string) => (Array.isArray(comments) ? comments : []).filter((c) => c.author_username === u).length;
  const iAmPending = !!meName && latest.get(meName) === 'pending';
  const canAct = (canApprove || iAmPending) && !approved && requested.length > 0;

  const submitReview = async (status: 'approved' | 'changes_requested', body?: string) => {
    setBusy(true);
    try {
      await apiFetch(`/workspaces/${slug}/documents/${docId}/reviews`, {
        method: 'POST', body: JSON.stringify({ status, body: body ?? null, revision_number: revNum ?? null }),
      });
      toast.success(status === 'approved' ? 'Approved' : 'Changes requested');
      setOpen(false); onApprovalChanged();
    } catch (e: any) { toast.error(e?.message || 'Action failed'); } finally { setBusy(false); }
  };
  const requestChanges = () => { const reason = window.prompt('Request changes — what needs to change?'); if (reason) submitReview('changes_requested', reason); };

  const reviewDialog = (
    <RequestReviewDialog slug={slug} docId={docId} open={requestOpen} onClose={() => setRequestOpen(false)} onRequested={onApprovalChanged} />
  );

  const wellDivider = <span aria-hidden data-people-divider="" className="mx-1 h-4 w-px shrink-0 bg-foreground/15" />;
  const avatarSize = inWell ? 'h-[26px] w-[26px]' : 'h-7 w-7';

  // No people resolved yet — still let an editor kick off review from a plain button.
  if (names.length === 0) {
    if (!canRequestReview || approved) return null;
    return (
      <>
        {inWell ? (
          <button type="button" onClick={() => setRequestOpen(true)}
            className={cn(SEGMENT, 'inset-well-item gap-1.5 px-2.5 text-[12.5px] font-medium text-foreground/70')}>
            <UserCheck aria-hidden className="h-3.5 w-3.5" /> Request review
          </button>
        ) : (
          <Button size="sm" variant="outline" className="h-8 gap-1.5" onClick={() => setRequestOpen(true)}>
            <UserCheck className="h-3.5 w-3.5" /> Request review
          </Button>
        )}
        {inWell && wellDivider}
        {reviewDialog}
      </>
    );
  }
  const shown = names.slice(0, 4);
  const extra = names.length - shown.length;

  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button title="Sharing & review" className={cn('flex items-center rounded-full outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring', inWell ? 'p-0 hover:opacity-90' : 'p-0.5 hover:bg-muted')}>
            <div className="flex items-center">
              {shown.map((n, i) => {
                const st = latest.get(n); const cc = commentCount(n);
                return (
                  <span key={n} className="relative" style={{ marginLeft: i === 0 ? 0 : -7, zIndex: shown.length - i }}>
                    {/* Theme colours, like the nav rail's avatar: you in the primary colour, others in its tint. */}
                    <span className={cn('flex items-center justify-center rounded-full border-2 border-card text-[10px] font-semibold', avatarSize,
                      n === meName ? 'bg-primary text-primary-foreground dark:bg-accent dark:text-accent-foreground dark:ring-1 dark:ring-inset dark:ring-primary' : 'bg-accent text-accent-foreground')}>
                      {initials(n)}
                    </span>
                    {st === 'approved' ? (
                      <span className="absolute -bottom-0.5 -right-0.5 flex h-3.5 w-3.5 items-center justify-center rounded-full border border-card bg-success text-white"><Check className="h-2 w-2" strokeWidth={3} /></span>
                    ) : cc > 0 ? (
                      <span className="absolute -bottom-0.5 -right-0.5 flex h-3.5 min-w-3.5 items-center justify-center rounded-full border border-card bg-primary px-0.5 text-[8px] font-bold text-white">{cc}</span>
                    ) : st === 'pending' ? (
                      <span className="absolute -bottom-0.5 -right-0.5 flex h-3.5 w-3.5 items-center justify-center rounded-full border border-card bg-warning text-white"><Clock className="h-2 w-2" strokeWidth={3} /></span>
                    ) : null}
                  </span>
                );
              })}
              {extra > 0 && (
                <span className={cn('ml-[-7px] flex items-center justify-center rounded-full border-2 border-card bg-muted text-[10px] font-semibold text-muted-foreground', avatarSize)}>+{extra}</span>
              )}
            </div>
          </button>
        </PopoverTrigger>
        <PopoverContent align="end" className="w-80 p-0">
          <div className="flex items-center gap-2 border-b border-border px-3.5 py-3">
            <span className={cn('h-2 w-2 rounded-full', approved ? 'bg-success' : inReview ? 'bg-warning' : 'bg-muted-foreground')} />
            <span className="text-[13px] font-semibold">
              {approved ? 'Approved · locked' : inReview ? `In review · ${approvedCount} of ${requested.length} approved` : 'Not in review'}
            </span>
          </div>

          <div className="max-h-56 space-y-0.5 overflow-y-auto p-2">
            {names.map((n) => {
              const st = latest.get(n); const cc = commentCount(n);
              return (
                <div key={n} className="flex items-center gap-2 rounded-md px-1.5 py-1.5">
                  <span className={cn('flex h-6 w-6 items-center justify-center rounded-full text-[9px] font-semibold', n === meName ? 'bg-primary text-primary-foreground dark:bg-accent dark:text-accent-foreground dark:ring-1 dark:ring-inset dark:ring-primary' : 'bg-accent text-accent-foreground')}>{initials(n)}</span>
                  <span className="min-w-0 flex-1 truncate text-[12.5px]">{n === meName ? 'You' : n}</span>
                  {cc > 0 && (
                    <span className="inline-flex items-center gap-0.5 text-[11px] text-muted-foreground" title={`${cc} comment${cc === 1 ? '' : 's'}`}>
                      <MessageSquare className="h-3 w-3" /> {cc}
                    </span>
                  )}
                  {st === 'approved' ? (
                    <span className="inline-flex items-center gap-1 text-[11.5px] font-medium text-success"><Check className="h-3.5 w-3.5" /> Approved</span>
                  ) : st === 'changes_requested' ? (
                    <span className="inline-flex items-center gap-1 text-[11.5px] font-medium text-destructive"><Ban className="h-3 w-3" /> Changes</span>
                  ) : st === 'pending' ? (
                    <span className="inline-flex items-center gap-1 text-[11.5px] font-medium text-warning"><Clock className="h-3 w-3" /> Pending</span>
                  ) : null}
                </div>
              );
            })}
          </div>

          <div className="flex flex-col gap-2 border-t border-border p-2.5">
            {canAct && (
              <div className="flex gap-2">
                <Button size="sm" className="h-8 flex-1 gap-1.5" onClick={() => submitReview('approved')} disabled={busy}>
                  {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ShieldCheck className="h-3.5 w-3.5" />} Approve
                </Button>
                <Button size="sm" variant="outline" className="h-8 flex-1 gap-1.5" onClick={requestChanges} disabled={busy}>
                  <Ban className="h-3.5 w-3.5" /> Request changes
                </Button>
              </div>
            )}
            {canRequestReview && !approved && (
              <Button size="sm" variant={requested.length > 0 ? 'outline' : 'default'} className="h-8 gap-1.5"
                onClick={() => { setOpen(false); setRequestOpen(true); }}>
                <UserCheck className="h-3.5 w-3.5" /> {requested.length > 0 ? 'Add reviewers' : 'Request review'}
              </Button>
            )}
          </div>
        </PopoverContent>
      </Popover>
      {inWell && wellDivider}
      {reviewDialog}
    </>
  );
}

function RailTab({ active, onClick, icon: Icon, children }: { active: boolean; onClick: () => void; icon: typeof Sparkles; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      className={cn('flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-[8px] px-2.5 py-1.5 text-[12px] font-semibold transition-colors',
        active ? 'bg-accent text-primary' : 'text-muted-foreground hover:bg-muted')}
    >
      <Icon className="h-3.5 w-3.5" /> {children}
    </button>
  );
}

function RailEmpty({ icon: Icon, text }: { icon: typeof Sparkles; text: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-12 text-center">
      <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-muted text-muted-foreground"><Icon className="h-5 w-5" /></span>
      <p className="max-w-[220px] text-[12.5px] leading-[18px] text-muted-foreground">{text}</p>
    </div>
  );
}

// The document's own AI chat — the assistant that reads and edits THIS document. Repo-bound specs use
// the repo Spec Agent (inline draft/refine/scan); a repo-less workspace doc uses the workspace chat,
// resolved to (or started as) the session attached to this document. Inline — no "Open in Ask".
function DocAiChat({ slug, doc, docId, onApplied, seedReference }: {
  slug: string; doc: WorkspaceDoc; docId: string; onApplied: () => void;
  seedReference?: { text: string; nonce: number } | null;
}) {
  if (doc.owner && doc.repo) {
    return (
      <SpecAgentPane
        owner={doc.owner}
        repo={doc.repo}
        docId={docId}
        currentContent={doc.current_revision?.content_text || ''}
        isLocked={!!doc.is_locked}
        onApplied={onApplied}
        seedReference={seedReference}
      />
    );
  }
  return <WorkspaceDocChat slug={slug} docId={docId} onApplied={onApplied} seedReference={seedReference} />;
}

// Inline workspace chat for a repo-less document: find the chat session already attached to this doc
// (the one that drafted it, document_id === docId); if none exists, offer to start one. Renders the
// same SessionChat used in Ask, bound to the doc so its edits land on this spec.
function WorkspaceDocChat({ slug, docId, onApplied, seedReference }: {
  slug: string; docId: string; onApplied: () => void; seedReference?: { text: string; nonce: number } | null;
}) {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    apiFetch<{ sessions: { id: string; document_id?: string | null }[] }>(`/workspaces/${slug}/chat-sessions`)
      .then((r) => {
        if (cancelled) return;
        const s = (r?.sessions ?? []).find((x) => x.document_id === docId);
        setSessionId(s?.id ?? null);
      })
      .catch(() => { if (!cancelled) setSessionId(null); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [slug, docId]);

  // New doc-bound chat (bound to THIS document so its edits land on this spec). Used by both the
  // empty-state button and the History popover's "New chat".
  const start = async () => {
    setStarting(true);
    try {
      const s = await apiFetch<{ id: string }>(`/workspaces/${slug}/chat-sessions`,
        { method: 'POST', body: JSON.stringify({ document_id: docId }) });
      setSessionId(s.id);
    } catch { toast.error('Could not start a chat for this document'); }
    finally { setStarting(false); }
  };

  // "Add to chat" arrived but there's no session yet → auto-start one, then SessionChat seeds the quote.
  useEffect(() => {
    if (seedReference && !sessionId && !loading && !starting) void start();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seedReference?.nonce, loading]);

  if (loading) {
    return <div className="flex flex-1 items-center justify-center"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>;
  }
  if (sessionId) {
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        {/* History — switch between this document's chats or start a new one (top-right). */}
        <div className={cn('flex shrink-0 items-center justify-end border-b border-border px-2', PANEL_HEADER_H)}>
          <ChatHistoryPopover slug={slug} scopeDocId={docId} activeSessionId={sessionId}
            onSelect={setSessionId} onNew={start} busy={starting} />
        </div>
        <div className="relative min-h-0 flex-1">
          <div className="absolute inset-0 flex flex-col overflow-hidden">
            <SessionChat key={sessionId} slug={slug} sessionId={sessionId} boundDocId={docId}
              onSpecEdited={onApplied} seedReference={seedReference} />
          </div>
        </div>
      </div>
    );
  }
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center">
      <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary"><Sparkles className="h-6 w-6" /></span>
      <p className="text-sm text-muted-foreground">Chat with Docstride about this document — draft, refine, or scan it, right here.</p>
      <Button size="sm" className="gap-1.5" onClick={start} disabled={starting}>
        {starting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />} Start a chat
      </Button>
    </div>
  );
}

// Post-approval Readiness rail (the design's docApproved › Readiness): the "Approved · locked" card,
// a spec-readiness rollup from the real readiness signals (AC coverage headline + a met / needs-work /
// blocked breakdown), and an "Open readiness report" toggle that reveals the assessment detail.
interface Readiness {
  objective: {
    ac: { met: number; total: number; pct: number | null };
    assumptions: { total: number; unvalidated: number; validated: number; at_risk: number; invalidated: number };
    open_questions?: { total: number; unknown: number; needs_decision: number; inferred: number; known: number };
    open_changes: number; blockers: number;
  };
  assessment: { dimensions?: Record<string, { score: number | null; note: string }>; summary?: string | null } | null;
}
const DIM_LABEL: Record<string, string> = {
  business_requirements: 'Business requirements', user_flows: 'User flows', edge_cases: 'Edge cases',
  engineering_questions: 'Engineering questions', security_review: 'Security review', analytics_instrumentation: 'Analytics instrumentation',
};
function scoreCls(s: number | null): string {
  if (s == null) return 'bg-muted-foreground/40';
  if (s >= 80) return 'bg-success'; if (s >= 60) return 'bg-warning'; return 'bg-destructive';
}

function ReadinessRail({ slug, docId, revNum }: { slug: string; docId: string; revNum?: number }) {
  const [r, setR] = useState<Readiness | null>(null);
  const [loading, setLoading] = useState(true);
  const [assessing, setAssessing] = useState(false);
  const [showReport, setShowReport] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    apiFetch<Readiness>(`/workspaces/${slug}/documents/${docId}/readiness`)
      .then((d) => { if (!cancelled) setR(d); })
      .catch(() => { if (!cancelled) setR(null); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [slug, docId]);

  const assess = async () => {
    setAssessing(true);
    try { setR(await apiFetch<Readiness>(`/workspaces/${slug}/documents/${docId}/readiness/assess`, { method: 'POST', body: '{}' })); setShowReport(true); }
    catch { toast.error('Could not assess readiness'); }
    finally { setAssessing(false); }
  };

  const o = r?.objective;
  const met = o?.ac.met ?? 0;
  const total = o?.ac.total ?? 0;
  const blocked = o?.blockers ?? 0;
  const needsWork = Math.max(0, total - met - blocked);
  const dims = r?.assessment?.dimensions || {};

  return (
    <div className="space-y-3">
      {/* Approved · locked */}
      <div className="rounded-[12px] border border-success/30 bg-success/10 p-3">
        <div className="flex items-center gap-2">
          <CheckCircle2 className="h-3.5 w-3.5 text-success" />
          <span className="flex-1 text-[12.5px] font-semibold text-success">Approved · locked</span>
        </div>
        <p className="mt-1 text-[12px] leading-[17px] text-success/90">
          All reviewers approved{revNum != null ? `. Comments are archived with v${revNum}.` : ' and comments are archived.'}
        </p>
      </div>

      {/* Spec readiness rollup */}
      <div className="rounded-[12px] border border-border p-3 shadow-panel">
        <div className="mb-2 flex items-center gap-2">
          <span className="flex-1 text-[12.5px] font-semibold">Spec readiness</span>
          <span className="text-[12.5px] font-semibold">{loading ? '—' : `${met} / ${total}`}</span>
        </div>
        {loading ? (
          <div className="flex justify-center py-4"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
        ) : total === 0 ? (
          <p className="py-2 text-[12px] text-muted-foreground">No acceptance criteria recorded yet.</p>
        ) : (
          <>
            <div className="flex gap-[3px]">
              {met > 0 && <span className="h-[6px] rounded-full bg-success" style={{ flexGrow: met }} />}
              {needsWork > 0 && <span className="h-[6px] rounded-full bg-warning" style={{ flexGrow: needsWork }} />}
              {blocked > 0 && <span className="h-[6px] rounded-full bg-destructive" style={{ flexGrow: blocked }} />}
            </div>
            <div className="mt-3 flex flex-col gap-2">
              <ReadinessRow color="bg-success" label="Meets the criteria" value={met} />
              <ReadinessRow color="bg-warning" label="Needs work" value={needsWork} />
              <ReadinessRow color="bg-destructive" label="Blocked — conflict" value={blocked} />
            </div>
          </>
        )}
        <button
          onClick={() => (r?.assessment?.dimensions ? setShowReport((v) => !v) : assess())}
          disabled={assessing}
          className="mt-3 flex h-[29px] w-full items-center justify-center gap-1.5 rounded-[8px] border border-border bg-card text-[12px] font-medium text-muted-foreground hover:bg-muted disabled:opacity-60"
        >
          {assessing ? <><Loader2 className="h-3.5 w-3.5 animate-spin" /> Assessing…</>
            : showReport ? 'Hide readiness report' : 'Open readiness report'}
        </button>
      </div>

      {/* Readiness report detail — the LLM dimension assessment (assessed on demand). */}
      {showReport && r?.assessment && (
        <div className="rounded-[12px] border border-border p-3">
          {r.assessment.summary && <p className="mb-2 text-[12px] leading-[17px] text-muted-foreground">{r.assessment.summary}</p>}
          <div className="space-y-1.5">
            {Object.entries(DIM_LABEL).filter(([k]) => dims[k]).map(([k, label]) => {
              const d = dims[k];
              return (
                <div key={k} className="flex items-center gap-2 text-[11.5px]" title={d.note}>
                  <span className="w-[130px] shrink-0 truncate text-muted-foreground">{label}</span>
                  <div className="h-1.5 flex-1 rounded bg-muted"><div className={`h-1.5 rounded ${scoreCls(d.score)}`} style={{ width: `${d.score ?? 0}%` }} /></div>
                  <span className="w-6 shrink-0 text-right tabular-nums">{d.score ?? '—'}</span>
                </div>
              );
            })}
            {Object.keys(dims).length === 0 && <p className="text-[12px] text-muted-foreground">No assessment dimensions yet.</p>}
          </div>
        </div>
      )}
    </div>
  );
}

function ReadinessRow({ color, label, value }: { color: string; label: string; value: number }) {
  return (
    <div className="flex items-center gap-2">
      <span className={cn('h-[7px] w-[7px] shrink-0 rounded-[2px]', color)} />
      <span className="flex-1 text-[12px] text-muted-foreground">{label}</span>
      <span className="text-[12px] font-semibold">{value}</span>
    </div>
  );
}

// Interactive comment threads for the document (workspace-scoped comments API). Flat rendering of
// top-level comments with nested replies (via parent_comment_id); each comment supports reply,
// resolve/reopen, and emoji reactions, plus a bottom composer for a new top-level comment. All writes
// reuse the exact endpoints line-comments-view uses; after each mutation we refetch the list.
// The document title, editable in place. Click to turn the <h1> into an input; Enter / blur saves via
// PATCH (repo- or workspace-scoped, same base the editor uses for revisions), Escape cancels. Read-only
// viewers get a plain heading. Renaming here also updates the breadcrumb + tree on the next refetch.
function EditableTitle({ title, editBasePath, canEdit, onRenamed }: {
  title: string; editBasePath: string; canEdit: boolean; onRenamed: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [val, setVal] = useState(title);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (!editing) setVal(title); }, [title, editing]);

  const save = async () => {
    const next = val.trim();
    setEditing(false);
    if (!next || next === title) { setVal(title); return; }
    setBusy(true);
    try {
      await apiFetch(editBasePath, { method: 'PATCH', body: JSON.stringify({ title: next }) });
      onRenamed();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to rename document');
      setVal(title);
    } finally { setBusy(false); }
  };

  if (!canEdit) {
    return <h1 className="mb-5 text-[28px] font-semibold leading-tight tracking-tight">{title}</h1>;
  }
  if (editing) {
    return (
      <input
        autoFocus value={val} disabled={busy}
        onChange={(e) => setVal(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === 'Enter') { e.preventDefault(); void save(); }
          if (e.key === 'Escape') { setVal(title); setEditing(false); }
        }}
        aria-label="Document title"
        className="mb-5 w-full rounded border-b border-primary/50 bg-transparent text-[28px] font-semibold leading-tight tracking-tight outline-none focus:border-primary"
      />
    );
  }
  return (
    <h1
      onClick={() => setEditing(true)}
      title="Click to rename"
      className="mb-5 cursor-text rounded text-[28px] font-semibold leading-tight tracking-tight transition-colors hover:text-foreground/75"
    >
      {title}
    </h1>
  );
}

// A controlled view over the document's comments (the ONE shared list from DocumentView) — no fetch of
// its own, so it never drifts from the highlights. `focus` (a thread pointed at from its document
// highlight) switches to the tab holding it and scrolls its card into view + flashes it; clicking a
// card's anchor calls `onFocusComment` to reveal it back in the document.
function CommentsList({
  slug, uploadPath, canComment, comments, everyComment, onReply, onReact, onToggleResolve, onAddTopLevel, focus, onFocusComment,
}: {
  slug: string; uploadPath: string; canComment: boolean;
  comments: DocComment[];
  /** Every version's comments: the Resolved tab is the review history, so it includes earlier versions' rounds. */
  everyComment?: DocComment[];
  onReply: (parentId: string, body: string, attachmentIds: string[]) => Promise<void>;
  onReact: (id: string, emoji: string) => void;
  onToggleResolve: (id: string) => void;
  onAddTopLevel: (body: string, attachmentIds: string[]) => Promise<void>;
  focus: { id: string; nonce: number } | null;
  onFocusComment: (topId: string) => void;
}) {
  const all = comments;
  const top = all.filter((c) => !c.parent_comment_id);
  const open = top.filter((c) => !c.resolved);
  // Resolved = this version's resolved threads + earlier versions' (their review rounds), never drafts.
  const here = new Set(all.map((c) => c.id));
  const history = everyComment ?? all;
  const historyTop = history.filter((c) => !c.parent_comment_id && !c.pending);
  const resolved = historyTop.filter((c) => c.resolved);
  const childrenOf = (id: string) => history.filter((c) => c.parent_comment_id === id);
  const [tab, setTab] = useState<'open' | 'resolved'>('open');
  const [openRounds, setOpenRounds] = useState<Set<string>>(() => new Set());   // older rounds the reader unfolded
  const listRef = useRef<HTMLDivElement>(null);
  const handledNonce = useRef<number | null>(null);

  // Reveal the focused thread: flip to its tab (auto-switch open ⟷ resolved), then scroll + flash it.
  // Guard on the focus nonce so an unrelated refetch (e.g. after a reply) doesn't re-flash the card.
  useEffect(() => {
    if (!focus || handledNonce.current === focus.nonce) return;
    const c = all.find((x) => x.id === focus.id);
    if (!c) return;   // data not loaded yet — try again when `all` updates
    handledNonce.current = focus.nonce;
    setTab(c.resolved ? 'resolved' : 'open');
    if (c.resolved && c.batch_id) setOpenRounds((cur) => new Set(cur).add(c.batch_id!));   // unfold its round
    const t = window.setTimeout(() => {
      const el = listRef.current?.querySelector<HTMLElement>(`[data-comment-id="${focus.id}"]`);
      if (!el) return;
      el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      el.classList.add('rail-cmt--flash');
      window.setTimeout(() => el.classList.remove('rail-cmt--flash'), 1300);
    }, 40);
    return () => window.clearTimeout(t);
  }, [focus, all]);

  const shown = tab === 'open' ? open : resolved;
  const rounds = groupByRound(historyTop, resolved);

  return (
    <div className="space-y-2.5" ref={listRef}>
      <style>{`.rail-cmt--flash{animation:rail-cmt-flash 1.3s ease;border-radius:10px}@keyframes rail-cmt-flash{0%,100%{box-shadow:0 0 0 0 hsl(var(--warning)/0)}25%{box-shadow:0 0 0 2px hsl(var(--warning)/0.6)}70%{box-shadow:0 0 0 2px hsl(var(--warning)/0.35)}}`}</style>
      {/* Comments · Resolved tabs — resolving a thread moves it to the Resolved tab (reopen brings it back). */}
      <div className="flex items-center gap-1 rounded-[9px] bg-muted/60 p-0.5">
        {([['open', 'Comments', open.length], ['resolved', 'Resolved', resolved.length]] as const).map(([key, label, n]) => (
          <button key={key} type="button" onClick={() => setTab(key)}
            className={cn('flex flex-1 items-center justify-center gap-1.5 rounded-[6px] px-2 py-1 text-[12px] font-medium transition-colors',
              tab === key ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground')}>
            {label}
            <span className={cn('rounded-full px-1.5 text-[10.5px] tabular-nums', tab === key ? 'bg-muted text-muted-foreground' : 'text-muted-foreground/70')}>{n}</span>
          </button>
        ))}
      </div>

      {shown.length === 0 && (
        <p className="px-1 py-6 text-center text-[12px] text-muted-foreground">
          {tab === 'open' ? 'No open comments.' : 'Nothing resolved yet.'}
        </p>
      )}
      {tab === 'open' && shown.map((c) => (
        <CommentThread key={c.id} c={c} childrenOf={childrenOf} slug={slug} uploadPath={uploadPath} canComment={canComment}
          onReply={onReply} onReact={onReact} onToggleResolve={onToggleResolve}
          onFocus={c.anchor_text ? () => onFocusComment(c.id) : undefined} />
      ))}
      {/* Resolved, grouped by the review each comment went out in: newest round open, older ones folded. */}
      {tab === 'resolved' && rounds.map((g, i) => (
        <details key={g.key || 'other'} open={i === 0 || rounds.length === 1 || openRounds.has(g.key)} data-review-round={g.n ?? 'other'}
          onToggle={(e) => { const isOpen = (e.currentTarget as HTMLDetailsElement).open; setOpenRounds((cur) => {
            const next = new Set(cur); if (isOpen) next.add(g.key); else next.delete(g.key); return next; }); }}
          className="group rounded-[10px] border border-border/70">
          <summary className="flex cursor-pointer list-none items-center gap-2 px-2.5 py-2 [&::-webkit-details-marker]:hidden">
            <ChevronRight aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform group-open:rotate-90" />
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[12px] font-semibold">
                {g.n != null ? `Round ${g.n}` : 'Other comments'}
                {g.author && <span className="font-normal text-muted-foreground"> · {g.author}</span>}
                {g.version != null && <span className="font-normal text-muted-foreground"> · on v{g.version}</span>}
              </span>
              <span className="block truncate text-[11px] text-muted-foreground">
                {g.comments.length} comment{g.comments.length === 1 ? '' : 's'}
                {g.resolvedBy.length > 0 && ` · resolved by ${g.resolvedBy.join(', ')}`}
                {g.submittedAt && ` · ${when(g.submittedAt).rel}`}
              </span>
            </span>
          </summary>
          <div className="space-y-2.5 px-1 pb-1">
            {g.comments.map((c) => (
              // A thread from an earlier version is history: no highlight here to jump to, and reopening it
              // would send it to a version nobody is reading — so it's read-only.
              <CommentThread key={c.id} c={c} childrenOf={childrenOf} slug={slug} uploadPath={uploadPath} canComment={canComment && here.has(c.id)}
                onReply={onReply} onReact={onReact} onToggleResolve={onToggleResolve}
                onFocus={c.anchor_text && here.has(c.id) ? () => onFocusComment(c.id) : undefined} />
            ))}
          </div>
        </details>
      ))}

      {/* New comments are always "open", so the composer lives on the Comments tab. */}
      {canComment && tab === 'open' && <TopLevelComposer slug={slug} uploadPath={uploadPath} onSubmit={onAddTopLevel} />}
    </div>
  );
}

// The thread opened from a comment highlight, shown INSIDE the document right under the highlighted
// line — like a GitHub pull-request review thread: the text below moves down instead of being covered.
// Header (Comment · N replies · Resolve · ✕), the quoted text, each message beside its avatar with its
// replies indented, then "Reply…" which opens the full comment box (Write / Preview, formatting, files).
// Uses the shared handlers, so acting here updates the rail and highlights too.
function InlineThread({
  top, childrenOf, slug, uploadPath, canComment, onClose, onReply, onReact, onToggleResolve,
}: {
  top: DocComment; childrenOf: (id: string) => DocComment[];
  slug: string; uploadPath: string; canComment: boolean; onClose: () => void;
  onReply: (parentId: string, body: string, attachmentIds: string[]) => Promise<void>;
  onReact: (id: string, emoji: string) => void;
  onToggleResolve: (id: string) => void;
}) {
  const countReplies = (id: string): number => childrenOf(id).reduce((n, r) => n + 1 + countReplies(r.id), 0);
  const replyCount = countReplies(top.id);
  const [replying, setReplying] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  // Bring the thread into view when it opens (it may open near the bottom of the screen).
  useEffect(() => { rootRef.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }, [top.id]);

  return (
    <div ref={rootRef} role="region" aria-label="Comment thread" data-inline-thread={top.id}
      className="w-full overflow-hidden rounded-xl border border-border bg-card text-foreground shadow-sm"
      onKeyDown={(e) => { if (e.key === 'Escape' && !e.defaultPrevented) { e.stopPropagation(); onClose(); } }}>
      <div className="flex items-center gap-2 border-b border-border bg-muted/40 px-3.5 py-2">
        <MessageSquare aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
        <span className="text-[12.5px] font-semibold">Comment</span>
        {replyCount > 0 && <span className="text-[12px] text-muted-foreground">· {replyCount} {replyCount === 1 ? 'reply' : 'replies'}</span>}
        {top.resolved && <span className="text-[12px] text-success">· resolved</span>}
        <div className="ml-auto flex items-center gap-3">
          {canComment && (
            <button type="button" onClick={() => onToggleResolve(top.id)}
              className="text-[12px] font-medium text-muted-foreground hover:text-foreground">
              {top.resolved ? 'Reopen' : 'Resolve conversation'}
            </button>
          )}
          <button type="button" onClick={onClose} className="text-muted-foreground hover:text-foreground" aria-label="Close thread" title="Close (Esc)">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
      <div className="px-3.5 py-2.5">
        {top.anchor_text && (
          <div title={top.anchor_text}
            className="mb-2 truncate rounded-md border-l-2 border-warning bg-warning/10 px-2 py-1 text-[12px] italic text-muted-foreground">
            “{describeVisualAnchor(top.anchor_text)}”
          </div>
        )}
        <PopoverMessage c={top} slug={slug} childrenOf={childrenOf} canComment={canComment} onReact={onReact} />
      </div>
      {canComment && (
        <div className="border-t border-border bg-muted/20 px-3.5 py-2.5">
          {replying ? (
            <CommentComposer slug={slug} uploadPath={uploadPath} placeholder="Reply… @ to mention" submitLabel="Reply"
              onCancel={() => setReplying(false)}
              onSubmit={async (body, ids) => { await onReply(top.id, body, ids); setReplying(false); }} />
          ) : (
            <button type="button" onClick={() => setReplying(true)}
              className="w-full rounded-md border border-border bg-background px-3 py-1.5 text-left text-[13px] text-muted-foreground hover:border-primary/50 hover:text-foreground">
              Reply…
            </button>
          )}
        </div>
      )}
    </div>
  );
}

// One message in the in-document popover: avatar beside the name, time and text, reactions on the right;
// its replies follow, indented under a thin line. Recurses for replies to replies.
function PopoverMessage({
  c, slug, childrenOf, canComment, onReact, depth = 0,
}: {
  c: DocComment; slug: string; childrenOf: (id: string) => DocComment[]; canComment: boolean;
  onReact: (id: string, emoji: string) => void; depth?: number;
}) {
  const replies = childrenOf(c.id);
  const [editing, setEditing] = useState(false);
  return (
    <div className={cn(depth > 0 && 'mt-2 border-l-2 border-border pl-3')} data-popover-comment-id={c.id}>
      <div className="flex items-start gap-2.5">
        <span aria-hidden className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[9px] font-semibold text-white"
          style={{ background: avatarColor(c.author_username || '?') }}>
          {initials(c.author_username)}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline gap-1.5 text-[12px] text-muted-foreground">
            <span className="font-semibold text-foreground">{c.author_username || 'Someone'}</span>
            {c.created_at && <span title={when(c.created_at).abs}>· {when(c.created_at).rel}</span>}
            {c.edited_at && <span title={`Edited ${when(c.edited_at).abs}`}>· edited</span>}
            <OwnCommentMenu id={c.id} author={c.author_username} onEdit={() => setEditing(true)} className="ml-auto" />
          </div>
          {editing
            ? <CommentEditBox id={c.id} slug={slug} initial={c.body} onDone={() => setEditing(false)} />
            : <MarkdownText content={c.body} className="text-[13px] leading-[19px]" />}
          <CommentFiles attachments={c.attachments} />
        </div>
        <div className="shrink-0">
          <RailReactions reactions={c.reactions || {}} onReact={(e) => onReact(c.id, e)} readOnly={!canComment} pickerAlign="right" />
        </div>
      </div>
      {replies.map((r) => (
        <PopoverMessage key={r.id} c={r} slug={slug} childrenOf={childrenOf} canComment={canComment} onReact={onReact} depth={depth + 1} />
      ))}
    </div>
  );
}

// A single comment card + its nested replies + an inline reply composer. Recurses so replies-to-replies
// nest (arbitrary depth), mirroring line-comments-view's CommentCard in a compact card styling.
function CommentThread({
  c, childrenOf, depth = 0, slug, uploadPath, canComment, onReply, onReact, onToggleResolve, onFocus,
}: {
  c: DocComment; childrenOf: (id: string) => DocComment[]; depth?: number; slug: string; uploadPath: string; canComment: boolean;
  onReply: (parentId: string, body: string, attachmentIds: string[]) => Promise<void>;
  onReact: (id: string, emoji: string) => void;
  onToggleResolve: (id: string) => void;
  /** Reveal this thread's anchor in the document (only wired at depth 0 for anchored threads). */
  onFocus?: () => void;
}) {
  const [replyOpen, setReplyOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const replies = childrenOf(c.id);
  const files = useCommentFiles(uploadPath);
  const drop = useFileDrop(files);

  const submit = async () => {
    if (!draft.trim() || busy || files.uploading) return;
    setBusy(true);
    try { await onReply(c.id, draft.trim(), files.ids); setDraft(''); files.clear(); setReplyOpen(false); } finally { setBusy(false); }
  };

  return (
    <div className={cn(depth > 0 && 'mt-2 border-l-2 border-border pl-3')} {...(depth === 0 ? { 'data-comment-id': c.id } : {})}>
      <div className={cn('rounded-[10px] p-2.5',
        depth === 0 ? 'border border-border bg-card' : 'bg-muted/50',   // replies: borderless + tinted, so the tree reads
        c.resolved && 'opacity-60')}>
        <div className="mb-1 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[11.5px] text-muted-foreground">
          <span className="flex h-5 w-5 items-center justify-center rounded-full text-[8.5px] font-semibold text-white" style={{ background: avatarColor(c.author_username || '?') }}>
            {initials(c.author_username)}
          </span>
          <span className="font-semibold text-foreground">{c.author_username || 'Someone'}</span>
          {c.created_at && <span title={when(c.created_at).abs}>· {when(c.created_at).rel}</span>}
          {c.edited_at && <span title={`Edited ${when(c.edited_at).abs}`}>· edited</span>}
          {c.resolved && <span className="text-success">· resolved</span>}
          {c.pending && (
            <span title="Only you can see this until you submit your review"
              className="rounded-full border border-dashed border-primary/60 px-1.5 text-[10.5px] font-medium text-primary">Pending</span>
          )}
          {canComment && !c.pending && (
            <button type="button" className="ml-auto hover:text-foreground" onClick={() => onToggleResolve(c.id)}>
              {c.resolved ? 'Reopen' : 'Resolve'}
            </button>
          )}
          <OwnCommentMenu id={c.id} author={c.author_username} onEdit={() => setEditing(true)} className={canComment ? '' : 'ml-auto'} />
        </div>
        {c.anchor_text && (onFocus ? (
          <button type="button" onClick={onFocus} title="Jump to this text in the document"
            className="mb-1 block w-full truncate rounded bg-warning/10 px-1.5 py-0.5 text-left text-[11px] text-warning hover:bg-warning/20">
            “{describeVisualAnchor(c.anchor_text)}”
          </button>
        ) : (
          <div className="mb-1 rounded bg-warning/10 px-1.5 py-0.5 text-[11px] text-warning">“{describeVisualAnchor(c.anchor_text)}”</div>
        ))}
        {editing
          ? <CommentEditBox id={c.id} slug={slug} initial={c.body} onDone={() => setEditing(false)} />
          : <MarkdownText content={c.body} className="text-[12.5px] leading-[18px]" />}
        <CommentFiles attachments={c.attachments} />
        <RailReactions reactions={c.reactions || {}} onReact={(e) => onReact(c.id, e)} readOnly={!canComment} />

        {canComment && (replyOpen ? (
          <div className="relative mt-2 rounded-md" {...drop.handlers}>
            {drop.dragging && <DropOverlay />}
            <MentionTextarea slug={slug} value={draft} onChange={(e) => setDraft(e.target.value)} rows={2}
              autoFocus placeholder="Reply… @ people — paste or drop files" className="text-sm" />
            <ComposerFileStrip files={files} className="mt-1.5" />
            <div className="mt-1 flex items-center justify-end gap-2">
              <AttachButton files={files} className="mr-auto" />
              <Button variant="ghost" size="sm" className="h-7 px-2 text-xs" onClick={() => { setReplyOpen(false); setDraft(''); files.clear(); }}>Cancel</Button>
              <Button size="sm" className="h-7 px-3 text-xs" onClick={submit} disabled={busy || files.uploading || !draft.trim()}>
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
        <CommentThread key={r.id} c={r} childrenOf={childrenOf} depth={depth + 1} slug={slug} uploadPath={uploadPath} canComment={canComment}
          onReply={onReply} onReact={onReact} onToggleResolve={onToggleResolve} />
      ))}
    </div>
  );
}

// Reaction chips + an add-reaction picker (compact variant of line-comments-view's ReactionBar).
// Clicking an existing chip toggles your own reaction; the "+" opens a small palette. Read-only shows
// existing chips only (no toggling, no picker).
// `pickerAlign="right"` opens the emoji palette leftwards from its button — for a button that sits at the
// right edge of its container (the in-document popover), where a rightward palette is cut off.
function RailReactions({ reactions, onReact, readOnly, pickerAlign = 'left' }: {
  reactions: Reactions; onReact: (emoji: string) => void; readOnly: boolean; pickerAlign?: 'left' | 'right';
}) {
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
              <div className={cn('absolute z-20 mt-1 flex gap-0.5 rounded-md border bg-popover p-1 shadow-md', pickerAlign === 'right' ? 'right-0' : 'left-0')}>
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
// payload (no line anchor) — confirmed against the live API — so we can add a comment without a line
// selection.
function TopLevelComposer({ slug, uploadPath, onSubmit }: {
  slug: string; uploadPath: string; onSubmit: (body: string, attachmentIds: string[]) => Promise<void>;
}) {
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const files = useCommentFiles(uploadPath);
  const drop = useFileDrop(files);
  const submit = async () => {
    if (!draft.trim() || busy || files.uploading) return;
    setBusy(true);
    try { await onSubmit(draft.trim(), files.ids); setDraft(''); files.clear(); } finally { setBusy(false); }
  };
  return (
    <div className="relative rounded-[12px] border border-border bg-card p-2.5" {...drop.handlers}>
      {drop.dragging && <DropOverlay />}
      <MentionTextarea slug={slug} value={draft} onChange={(e) => setDraft(e.target.value)} rows={2}
        placeholder="Comment or @mention… paste or drop files" className="text-sm" />
      <ComposerFileStrip files={files} className="mt-1.5" />
      <div className="mt-1 flex items-center justify-end gap-2">
        <AttachButton files={files} className="mr-auto" />
        <Button size="sm" className="h-8 px-3 text-xs" onClick={submit} disabled={busy || files.uploading || !draft.trim()}>
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Comment'}
        </Button>
      </div>
    </div>
  );
}

// ── Version history ─────────────────────────────────────────────────────────
// The History popover: a timeline of every revision with WHO changed it, WHEN, WHY (the revision
// summary — which for comment/suggestion-driven edits reads "Accepted suggestion by …"), and the
// line-level diff of WHAT changed in that version (vs the previous one). Read-only.

// Version labels (dev / qa / production …) — each sits on at most one version of a document.
type VersionLabelChip = { key: string; name: string; color: string; protected?: boolean };
type DocStage = { key: string; name: string; color: string; phase: string };

function LabelChips({ labels, className }: { labels?: VersionLabelChip[]; className?: string }) {
  if (!labels?.length) return null;
  return (
    <span className={cn('inline-flex flex-wrap items-center gap-1', className)}>
      {labels.map((l) => (
        <span key={l.key} title={l.protected ? `${l.name} (protected)` : l.name}
          className="inline-flex items-center gap-0.5 rounded-full border px-1.5 py-[1px] text-[10px] font-semibold leading-tight"
          style={{ borderColor: l.color, color: l.color }}>
          {l.protected && <Lock className="h-2.5 w-2.5" />}{l.name}
        </span>
      ))}
    </span>
  );
}

const PHASE_HOW: Record<string, string> = {
  review: 'Submits it for review', approved: 'Approves it (owner, admin or assigned reviewer)',
  rework: 'Requests changes (owner, admin or assigned reviewer)', editing: 'Reopens it for editing',
  building: 'Marks it in progress', done: 'Marks it done',
};

/** The document's stage pill — pick any stage. Within the current phase it just moves; into another
 *  phase the server runs that lifecycle step (submit / approve / request changes …) with its gates. */
function StageControl({ slug, docId, stage, onChanged }: { slug: string; docId: string; stage: DocStage; onChanged: () => void }) {
  const { data: stages } = useApi<DocStage[]>(`/workspaces/${slug}/document-stages`);
  const choose = async (key: string) => {
    try {
      await apiFetch(`/workspaces/${slug}/documents/${docId}/stage`, { method: 'PUT', body: JSON.stringify({ stage_key: key }) });
      onChanged();
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Could not change the stage'); }
  };
  // Where the doc sits in the workspace's stage order (Draft → … → Done): earlier stages coloured, the
  // current one a longer bar, later ones grey. Hover a dot for its name.
  const list = stages ?? [];
  const at = list.findIndex((st) => st.key === stage.key);
  const showProgress = at >= 0 && list.length > 1;
  // One inset well: the current stage is the raised chip (tinted with its colour), the progress dots sit
  // in the track after it.
  return (
    <span className={cn('inset-well inline-flex h-7 items-center gap-2 rounded-full p-0.5', showProgress && 'pr-2.5')}>
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button type="button" title="Document stage — click to change"
          className="inline-flex h-[22px] items-center gap-1.5 rounded-full px-2.5 text-[12px] font-semibold text-foreground outline-none transition-[filter] hover:brightness-95 focus-visible:ring-2 focus-visible:ring-ring"
          style={{ background: `color-mix(in srgb, ${stage.color} 14%, hsl(var(--card)))`, boxShadow: 'var(--thumb-shadow), 0 0 0 1px var(--well-edge)' }}>
          <span aria-hidden className="h-[7px] w-[7px] shrink-0 rounded-full" style={{ background: stage.color }} />
          {stage.name}
          <ChevronDown aria-hidden className="h-3 w-3 opacity-60" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">Stage</DropdownMenuLabel>
        {(stages ?? []).map((st) => {
          const samePhase = st.phase === stage.phase;
          return (
            <DropdownMenuItem key={st.key} onClick={() => st.key !== stage.key && void choose(st.key)}
              title={samePhase ? undefined : PHASE_HOW[st.phase]} className="flex items-center gap-2">
              <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: st.color }} />
              <span className="flex-1 truncate">{st.name}</span>
              {st.key === stage.key ? <Check className="h-3.5 w-3.5" /> : !samePhase && <span className="text-[10px] text-muted-foreground">{st.phase}</span>}
            </DropdownMenuItem>
          );
        })}
        <DropdownMenuSeparator />
        <div className="px-2 py-1 text-[10.5px] leading-snug text-muted-foreground">Moving to another phase runs that step — submit, approve, request changes — with its checks. Approving needs an owner, admin or assigned reviewer.</div>
      </DropdownMenuContent>
    </DropdownMenu>
    {showProgress && (
      <span role="img" aria-label={`Stage ${at + 1} of ${list.length}: ${stage.name}`} className="inline-flex items-center gap-1">
        {list.map((st, i) => (
          <span key={st.key} title={st.name}
            className={cn('h-1.5 rounded-full transition-all', i === at ? 'w-3.5' : 'w-1.5', i > at && 'bg-foreground/15')}
            style={i <= at ? { background: st.color } : undefined} />
        ))}
      </span>
    )}
    <StageMapInfo stages={stages ?? undefined} currentPhase={stage.phase} className={showProgress ? '' : 'mr-1'} />
    </span>
  );
}

interface HistoryRevision {
  id: string;
  revision_number: number;
  labels?: VersionLabelChip[];
  git_commit_sha?: string | null;
  git_commit_url?: string | null;
  git_sync_error?: string | null;
  base_revision_number?: number | null;
  editor_id: string;
  editor_username?: string | null;
  summary?: string | null;
  created_at: string;
  is_live?: boolean;
  is_draft?: boolean;
}
interface DocWithRevisions {
  current_revision?: { id?: string; revision_number?: number; content_text?: string } | null;
  revisions?: HistoryRevision[];
}

// Cosmetic markdown differences that the TipTap round-trip introduces are NOT real edits: trailing
// whitespace, the inline-vs-block callout marker (`> [!TIP] x` becomes `> [!TIP]` / `> x` after a
// round-trip), CRLFs, and runs of blank lines. We fold these out (a) before deciding "did this
// actually change?" — so merely opening a document in the editor doesn't stage a phantom draft from
// the serializer re-emitting the body — and (b) before diffing in History, so "Changes" shows what a
// person changed, not serializer noise. It never touches what's stored; only how we compare/diff.
function normalizeMd(md: string | null | undefined): string {
  // Code whitespace and Markdown hard breaks are meaningful history.
  return (md ?? '').replace(/\r\n?/g, '\n').trim();
}

// Minimal LCS line diff → rows tagged same / add / del (old = previous version, new = this version).
type DiffRow = { t: 'same' | 'add' | 'del'; text: string };
function lineDiff(oldText: string, newText: string): DiffRow[] {
  const a = oldText.split('\n');
  const b = newText.split('\n');
  const n = a.length, m = b.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--)
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const rows: DiffRow[] = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { rows.push({ t: 'same', text: a[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { rows.push({ t: 'del', text: a[i] }); i++; }
    else { rows.push({ t: 'add', text: b[j] }); j++; }
  }
  while (i < n) rows.push({ t: 'del', text: a[i++] });
  while (j < m) rows.push({ t: 'add', text: b[j++] });
  return rows;
}

// Was this revision driven by feedback? The summary is the only faithful signal (there's no
// revision→comment FK): comment/suggestion-acceptance writes summaries like "Accepted suggestion by
// <name>". We use it to badge such versions — never to invent a source that isn't recorded.
function isFeedbackDriven(summary?: string | null): boolean {
  const s = (summary || '').toLowerCase();
  return s.includes('suggestion') || s.includes('comment') || s.includes('feedback') || s.includes('review');
}

// "Who" label — the editor's name, falling back to a short id when the username isn't resolved.
function editorLabel(rev: HistoryRevision): string {
  return rev.editor_username || (rev.editor_id ? `${rev.editor_id.slice(0, 8)}…` : 'Unknown');
}

function HistoryAuthor({ rev, className }: { rev: HistoryRevision; className?: string }) {
  const name = editorLabel(rev);
  const t = when(rev.created_at);
  return (
    <span className={cn('flex items-center gap-1.5 text-[11.5px] text-muted-foreground', className)}>
      <span
        className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[8px] font-semibold text-white"
        style={{ backgroundColor: avatarColor(name) }}
      >
        {initials(rev.editor_username)}
      </span>
      <span className="font-medium text-foreground/80">{name}</span>
      {t.rel && <span title={t.abs}>· {t.rel}</span>}
    </span>
  );
}

// ── Version list ──────────────────────────────────────────────────────────────
// Opened from the version pill. The list of PUBLISHED snapshots (one per Publish); pick a past version
// to OPEN it — load it into the editor to view (and optionally edit). Opening mints NOTHING; only
// Publishing a change does. Deliberately separate from History (which shows what CHANGED in each
// version): this is pure "which version am I on / open another".
function VersionSwitcher({ slug, docId, currentRev, viewingRev, canOpen, onOpen, onBackToCurrent, onLabelsChanged }: {
  slug: string; docId: string; currentRev?: number; viewingRev?: number | null; canOpen: boolean;
  onOpen: (rev: { id: string; revision_number: number }) => void;
  onBackToCurrent: () => void;
  onLabelsChanged?: () => void;
}) {
  const { data: allLabels } = useApi<VersionLabelChip[]>(`/workspaces/${slug}/version-labels`);
  // Put a label on this version (moving it off whichever version had it), or take it off if it's here.
  const toggleLabel = async (label: VersionLabelChip, rev: HistoryRevision) => {
    const here = rev.labels?.some((l) => l.key === label.key);
    try {
      await apiFetch(`/workspaces/${slug}/documents/${docId}/labels/${label.key}`,
        here ? { method: 'DELETE' } : { method: 'PUT', body: JSON.stringify({ revision_number: rev.revision_number }) });
      await refetchVersions();
      onLabelsChanged?.();
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Could not update the label'); }
  };
  // While previewing a PAST version, the live version's row becomes a "switch back" action instead of a
  // static badge — so the current version is reachable from the list, not a dead end.
  const previewing = viewingRev != null;
  const { data, loading, error, refetch: refetchVersions } = useApi<DocWithRevisions>(`/workspaces/${slug}/documents/${docId}`);
  // Published versions only. The autosaved DRAFT (unpublished working copy on top of the current
  // version) isn't a real version — it becomes the current version when you Publish, and History
  // already records what changed. So it's never listed as its own "vN · Draft" row.
  const versions = useMemo(() => (data?.revisions ?? []).filter((r) => !r.is_draft), [data]);
  return (
    <div className="flex max-h-[70vh] flex-col text-sm">
      <div className="flex items-center gap-2 border-b border-border px-3.5 py-2.5">
        <GitCommitHorizontal className="h-3.5 w-3.5 text-muted-foreground" />
        <span className="text-[12.5px] font-semibold">Versions</span>
        {!loading && <span className="ml-auto text-[11px] text-muted-foreground">{versions.length} version{versions.length === 1 ? '' : 's'}</span>}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-1.5">
        {loading ? (
          <div className="flex justify-center py-8"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
        ) : error ? (
          <div className="px-3.5 py-6 text-center text-[12px] text-destructive">Couldn&apos;t load versions.</div>
        ) : versions.length === 0 ? (
          <div className="px-3.5 py-6 text-center text-[12px] text-muted-foreground">No versions yet.</div>
        ) : (
          versions.map((rev) => {
            const openable = canOpen && !rev.is_live;   // (drafts are already filtered out)
            const isViewing = viewingRev != null && rev.revision_number === viewingRev;
            return (
              <div key={rev.id} className={cn('flex items-center gap-2.5 rounded-md px-2 py-1.5 hover:bg-accent/50', isViewing && 'bg-warning/10')}>
                <span className={cn('flex h-6 w-6 shrink-0 items-center justify-center rounded-full font-mono text-[11px] font-bold',
                  rev.is_live ? 'bg-success/15 text-success' : isViewing ? 'bg-warning/20 text-warning' : 'bg-muted')}>{rev.revision_number}</span>
                <div className="min-w-0 flex-1">
                  <div className={cn('truncate text-[12.5px] font-medium', rev.is_live && 'text-success')}>{rev.summary || `Version ${rev.revision_number}`}</div>
                  <HistoryAuthor rev={rev} />
                  <LabelChips labels={rev.labels} className="mt-1" />
                </div>
                {(allLabels?.length ?? 0) > 0 && (
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <button type="button" title={`Labels for v${rev.revision_number}`}
                        className="inline-flex shrink-0 items-center gap-1 rounded-md border border-border bg-card px-1.5 py-1 text-[11px] text-muted-foreground hover:text-foreground">
                        <Tag className="h-3 w-3" />
                      </button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="w-52">
                      <DropdownMenuLabel className="text-[11px] text-muted-foreground">Label v{rev.revision_number}</DropdownMenuLabel>
                      {allLabels!.map((l) => {
                        const here = rev.labels?.some((x) => x.key === l.key);
                        return (
                          <DropdownMenuItem key={l.key} onClick={() => void toggleLabel(l, rev)} className="flex items-center gap-2">
                            <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: l.color }} />
                            <span className="flex-1">{l.name}</span>
                            {l.protected && <Lock className="h-3 w-3 text-muted-foreground" />}
                            {here && <Check className="h-3.5 w-3.5" />}
                          </DropdownMenuItem>
                        );
                      })}
                      <DropdownMenuSeparator />
                      <div className="px-2 py-1 text-[10.5px] leading-snug text-muted-foreground">A label sits on one version — choosing it here moves it.</div>
                    </DropdownMenuContent>
                  </DropdownMenu>
                )}
                {rev.is_live ? (
                  previewing ? (
                    <button type="button" onClick={onBackToCurrent}
                      title={`Switch to the current version (v${rev.revision_number})`}
                      className="inline-flex shrink-0 items-center gap-1 rounded-md border border-success/40 bg-success/5 px-2 py-1 text-[11px] font-semibold text-success hover:bg-success/15">
                      <ArrowLeft className="h-3 w-3" /> Switch to current
                    </button>
                  ) : (
                    <span className="inline-flex shrink-0 items-center gap-1 rounded bg-success/15 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-success"><Check className="h-3 w-3" strokeWidth={3} /> Current</span>
                  )
                ) : isViewing ? (
                  <span className="inline-flex shrink-0 items-center gap-1 rounded bg-warning/15 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-warning"><Eye className="h-3 w-3" /> Viewing</span>
                ) : openable ? (
                  <button type="button" onClick={() => onOpen({ id: rev.id, revision_number: rev.revision_number })}
                    title={`Open version ${rev.revision_number}`}
                    className="inline-flex shrink-0 items-center gap-1 rounded-md border border-border bg-card px-2 py-1 text-[11px] font-medium text-primary hover:bg-primary/10">
                    <Eye className="h-3 w-3" /> Open
                  </button>
                ) : null}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}

function DocumentHistory({ slug, docId, canRestore = false, onRestore, workingDraft, viewingRev }: {
  slug: string; docId: string; canRestore?: boolean; onRestore?: (revisionNumber: number) => void;
  workingDraft?: { text: string; base: number; author?: string | null; summary?: string | null } | null;
  viewingRev?: number | null;
}) {
  const { data, loading, error } = useApi<DocWithRevisions>(`/workspaces/${slug}/documents/${docId}`);
  const revisions = useMemo(() => {
    const saved = (data?.revisions ?? []).filter((r) => !r.is_draft);
    if (!workingDraft) return saved;
    return [{ id: 'working-draft', revision_number: Math.max(0, ...saved.map((r) => r.revision_number)) + 1,
      base_revision_number: workingDraft.base, editor_id: '', editor_username: workingDraft.author || 'You',
      summary: workingDraft.summary || 'Unpublished changes', created_at: new Date().toISOString(), is_draft: true }, ...saved];
  }, [data, workingDraft?.text, workingDraft?.base, workingDraft?.author, workingDraft?.summary]);
  const currentId = data?.current_revision?.id;
  const currentText = data?.current_revision?.content_text || '';
  const base = `/workspaces/${slug}/documents/${docId}`;

  const [selected, setSelected] = useState<HistoryRevision | null>(null);
  const [mode, setMode] = useState<'diff' | 'full'>('diff'); // "Changes" vs "Full text"
  // Diff base override — compare the selected version against ANY other version. null = the default
  // (the version it was built on), reset whenever a different version is selected.
  const [compareId, setCompareId] = useState<string | null>(null);
  useEffect(() => { setCompareId(null); }, [selected?.id]);
  const cache = useRef<Map<string, string>>(new Map());
  const [selText, setSelText] = useState<string | null>(null);
  const [prevText, setPrevText] = useState<string>('');
  const [busy, setBusy] = useState(false);

  // History opens straight to the CURRENT version's changes ("what changed in this version"); the
  // "All versions" back-link steps out to browse each earlier version's changes. One-shot per mount
  // (the popover remounts on reopen, so it always lands on the current version again).
  const autoPickedRef = useRef(false);
  useEffect(() => {
    // Wait for the saved versions: a working draft is listed before they load, and picking it then
    // would diff it against nothing (every line "added").
    if (autoPickedRef.current || loading || revisions.length === 0) return;
    const current = revisions.find((r) => r.is_draft)
      ?? revisions.find((r) => r.revision_number === viewingRev)
      ?? revisions.find((r) => r.is_live)
      ?? [...revisions].sort((a, b) => b.revision_number - a.revision_number)[0];
    if (current) { autoPickedRef.current = true; setSelected(current); setMode('diff'); }
  }, [revisions, loading]);

  // The revision immediately before the selected one (by number) — the diff's base ("what changed").
  const prevOf = (rev: HistoryRevision): HistoryRevision | null => {
    if (rev.base_revision_number != null) return revisions.find((r) => !r.is_draft && r.revision_number === rev.base_revision_number) ?? null;
    return revisions.filter((r) => !r.is_draft && r.revision_number < rev.revision_number)
      .sort((a, b) => b.revision_number - a.revision_number)[0] ?? null;
  };

  const fetchText = async (rev: HistoryRevision): Promise<string> => {
    if (rev.id === 'working-draft') return workingDraft?.text ?? '';
    if (rev.id === currentId) return currentText;
    const hit = cache.current.get(rev.id);
    if (hit != null) return hit;
    const r = await apiFetch<{ content_text?: string }>(`${base}/revisions/${rev.id}`);
    const t = r.content_text || '';
    cache.current.set(rev.id, t);
    return t;
  };

  // The diff's base: the picked comparison version, else the selected version's predecessor.
  const baseOf = (rev: HistoryRevision): HistoryRevision | null =>
    (compareId ? revisions.find((r) => r.id === compareId) : undefined) ?? prevOf(rev);

  useEffect(() => {
    if (!selected) { setSelText(null); setPrevText(''); return; }
    let cancelled = false;
    setBusy(true);
    const prev = baseOf(selected);
    Promise.all([fetchText(selected), prev ? fetchText(prev) : Promise.resolve('')])
      .then(([s, p]) => { if (!cancelled) { setSelText(s); setPrevText(p); } })
      .catch(() => { if (!cancelled) { setSelText(''); setPrevText(''); } })
      .finally(() => { if (!cancelled) setBusy(false); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected?.id, compareId, workingDraft?.text, currentId]);

  return (
    <div className="flex max-h-[70vh] flex-col text-sm">
      <div className="flex items-center gap-2 border-b border-border px-3.5 py-2.5">
        {selected ? (
          <button
            type="button"
            onClick={() => setSelected(null)}
            className="flex items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> All versions
          </button>
        ) : (
          <span className="flex items-center gap-1.5 text-[12.5px] font-semibold">
            <History className="h-3.5 w-3.5" /> Version history
          </span>
        )}
        {!selected && !loading && (
          <span className="ml-auto text-[11px] text-muted-foreground">{revisions.length} version{revisions.length === 1 ? '' : 's'}</span>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {loading ? (
          <div className="flex justify-center py-8"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
        ) : error ? (
          <div className="px-3.5 py-6 text-center text-[12px] text-destructive">Couldn&apos;t load history.</div>
        ) : revisions.length === 0 ? (
          <div className="px-3.5 py-6 text-center text-[12px] text-muted-foreground">No versions yet.</div>
        ) : selected ? (
          <HistoryDetail
            rev={selected} prev={baseOf(selected)} mode={mode} setMode={setMode}
            busy={busy} selText={selText} prevText={prevText}
            compareOptions={revisions.filter((r) => r.id !== selected.id)}
            onCompareChange={(id) => setCompareId(id)}
            canRestore={canRestore} onRestore={onRestore}
          />
        ) : (
          <ul className="divide-y divide-border">
            {revisions.map((rev) => {
              const feedback = isFeedbackDriven(rev.summary);
              // A concrete past version (not the live one, not a working draft) can be switched to.
              const canSwitch = canRestore && !!onRestore && !rev.is_live && !rev.is_draft;
              return (
                <li key={rev.id} className="flex items-stretch hover:bg-accent/60">
                  <button
                    type="button"
                    onClick={() => { setSelected(rev); setMode('diff'); }}
                    className="flex min-w-0 flex-1 items-start gap-3 px-3.5 py-2.5 text-left"
                  >
                    <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-muted font-mono text-[11px] font-bold">
                      {rev.revision_number}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-1.5">
                        <span className="min-w-0 flex-1 truncate font-medium">{rev.summary || 'Updated document'}</span>
                        {rev.is_live && (
                          <span className="shrink-0 rounded bg-success/15 px-1 py-0.5 text-[9px] font-semibold uppercase text-success">Current</span>
                        )}
                        {rev.is_draft && (
                          <span className="shrink-0 rounded bg-warning/15 px-1 py-0.5 text-[9px] font-semibold uppercase text-warning">Draft</span>
                        )}
                      </span>
                      <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1">
                        <HistoryAuthor rev={rev} />
                        <LabelChips labels={rev.labels} />
                        {rev.git_commit_sha && (
                          <a href={rev.git_commit_url ?? undefined} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}
                            title="Mirrored to GitHub in this commit"
                            className="inline-flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground hover:text-foreground">
                            <GitCommitHorizontal className="h-2.5 w-2.5" />{rev.git_commit_sha.slice(0, 7)}
                          </a>
                        )}
                        {rev.git_sync_error && !rev.git_commit_sha && (
                          <span title={rev.git_sync_error} className="rounded bg-destructive/10 px-1.5 py-0.5 text-[10px] text-destructive">GitHub sync failed</span>
                        )}
                        {feedback && (
                          <span className="inline-flex items-center gap-1 rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary">
                            <MessageSquare className="h-2.5 w-2.5" /> From feedback
                          </span>
                        )}
                      </span>
                    </span>
                    <ChevronRight className="mt-1.5 h-3.5 w-3.5 shrink-0 text-muted-foreground/60" />
                  </button>
                  {canSwitch && (
                    <button type="button" onClick={() => onRestore?.(rev.revision_number)}
                      title={`Open version ${rev.revision_number}`}
                      className="flex shrink-0 items-center gap-1 border-l border-border px-2.5 text-[11px] font-medium text-primary hover:bg-primary/10">
                      <Eye className="h-3 w-3" /> Open
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </div>
  );
}

function HistoryDetail({
  rev, prev, mode, setMode, busy, selText, prevText, canRestore = false, onRestore,
  compareOptions = [], onCompareChange,
}: {
  rev: HistoryRevision; prev: HistoryRevision | null;
  compareOptions?: HistoryRevision[]; onCompareChange?: (id: string) => void;
  mode: 'diff' | 'full'; setMode: (m: 'diff' | 'full') => void;
  busy: boolean; selText: string | null; prevText: string;
  canRestore?: boolean; onRestore?: (revisionNumber: number) => void;
}) {
  // Diff the NORMALIZED text so cosmetic round-trip noise (trailing whitespace, callout marker
  // reflow) doesn't show up as changes — "Changes" then reflects what a person actually edited. The
  // "Full text" view below still shows the stored content verbatim.
  const rows = useMemo(
    () => (selText == null ? [] : lineDiff(normalizeMd(prevText), normalizeMd(selText))),
    [prevText, selText],
  );
  const added = rows.filter((r) => r.t === 'add').length;
  const removed = rows.filter((r) => r.t === 'del').length;
  const feedback = isFeedbackDriven(rev.summary);
  const canSwitch = canRestore && !!onRestore && !rev.is_live && !rev.is_draft;

  return (
    <div className="flex flex-col">
      {/* Who / when / why — the change's provenance, stated plainly. */}
      <div className="space-y-2 border-b border-border px-3.5 py-3">
        <div className="flex items-center gap-2">
          <span className="flex h-6 items-center gap-1.5 rounded-[8px] border border-border bg-card px-2 font-mono text-[12px] font-semibold">
            v{rev.revision_number}
          </span>
          {rev.is_live && <span className="rounded bg-success/15 px-1.5 py-0.5 text-[9px] font-semibold uppercase text-success">Current</span>}
          {rev.is_draft && <span className="rounded bg-warning/15 px-1.5 py-0.5 text-[9px] font-semibold uppercase text-warning">Draft</span>}
          {canSwitch && (
            <button type="button" onClick={() => onRestore?.(rev.revision_number)}
              title={`Open version ${rev.revision_number}`}
              className="inline-flex items-center gap-1 rounded-md bg-primary px-2 py-1 text-[11px] font-semibold text-primary-foreground hover:opacity-90">
              <Eye className="h-3 w-3" /> Open this version
            </button>
          )}
          <HistoryAuthor rev={rev} className="ml-auto" />
        </div>
        <div className="rounded-[9px] bg-muted/50 px-2.5 py-2">
          <div className="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Why this changed</div>
          <div className="flex items-start gap-1.5 text-[12.5px] leading-[18px]">
            {feedback && <MessageSquare className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary" />}
            <span>{rev.summary || <span className="text-muted-foreground">No reason recorded for this version.</span>}</span>
          </div>
        </div>
      </div>

      {/* What changed — diff vs the previous version, or the full text of this version. */}
      <div className="flex items-center gap-2 px-3.5 py-2">
        <div className="inline-flex overflow-hidden rounded-[7px] border border-border">
          <button
            type="button" onClick={() => setMode('diff')}
            className={cn('flex items-center gap-1 px-2 py-1 text-[11px]', mode === 'diff' ? 'bg-accent font-medium' : 'text-muted-foreground hover:bg-accent/50')}
          >
            <GitCommitHorizontal className="h-3 w-3" /> Changes
          </button>
          <button
            type="button" onClick={() => setMode('full')}
            className={cn('flex items-center gap-1 border-l border-border px-2 py-1 text-[11px]', mode === 'full' ? 'bg-accent font-medium' : 'text-muted-foreground hover:bg-accent/50')}
          >
            <FileText className="h-3 w-3" /> Full text
          </button>
        </div>
        {mode === 'diff' && (
          <span className="ml-auto flex items-center gap-2 text-[11px]">
            {compareOptions.length > 0 && onCompareChange ? (
              <label className="flex items-center gap-1 text-muted-foreground">
                vs
                <select
                  value={prev?.id ?? ''}
                  onChange={(e) => onCompareChange(e.target.value)}
                  title="Compare this version against another version"
                  className="h-6 rounded-[6px] border border-border bg-card px-1 text-[11px] text-foreground"
                >
                  {!prev && <option value="" disabled>nothing (first version)</option>}
                  {compareOptions.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.is_draft ? 'Unpublished draft' : `v${r.revision_number}`}{r.is_live ? ' (current)' : ''}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <span className="text-muted-foreground">{prev ? `vs v${prev.revision_number}` : 'first version'}</span>
            )}
            {added > 0 && <span className="font-mono text-emerald-600 dark:text-emerald-400">+{added}</span>}
            {removed > 0 && <span className="font-mono text-red-600 dark:text-red-400">−{removed}</span>}
          </span>
        )}
      </div>

      <div className="max-h-[42vh] overflow-auto px-3.5 pb-3.5">
        {busy || selText == null ? (
          <div className="flex justify-center py-6"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
        ) : mode === 'full' ? (
          <pre className="whitespace-pre-wrap break-words rounded-[8px] border border-border bg-card p-2.5 font-mono text-[11.5px] leading-relaxed">{selText || ' '}</pre>
        ) : !prev ? (
          <div className="rounded-[8px] border border-border bg-card p-2.5">
            <div className="mb-1.5 text-[11px] text-muted-foreground">Initial version — no earlier version to compare against. Pick one above to compare.</div>
            <pre className="whitespace-pre-wrap break-words font-mono text-[11.5px] leading-relaxed">{selText || ' '}</pre>
          </div>
        ) : added === 0 && removed === 0 ? (
          <div className="rounded-[8px] border border-border bg-card p-2.5 text-[12px] text-muted-foreground">No text differences from {prev.is_draft ? "the unpublished draft" : `v${prev.revision_number}`}.</div>
        ) : (
          <pre className="overflow-x-auto rounded-[8px] border border-border bg-card p-2.5 font-mono text-[11.5px] leading-relaxed">
            {rows.map((row, i) => (
              <div key={i} className={cn(
                'px-1',
                row.t === 'add' && 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
                row.t === 'del' && 'bg-red-500/10 text-red-700 line-through dark:text-red-300',
              )}>
                <span className="select-none opacity-60">{row.t === 'add' ? '+ ' : row.t === 'del' ? '− ' : '  '}</span>{row.text || ' '}
              </div>
            ))}
          </pre>
        )}
      </div>
    </div>
  );
}
