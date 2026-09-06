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
 *       version pill, the Ask sparkle, and Share. Sharing / access / participants live in the Share
 *       dialog; approval status + Approve / Request changes live in the avatar popover.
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

import { useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { useApi, apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { SpecAgentPane } from '@/app/(app)/[owner]/[repo]/docs/[docId]/spec-agent-pane';
import { SessionChat } from '@/components/builder/session-chat';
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
import { DocOutlineRail, type OutlineItem, parseSections } from '@/components/documents/doc-outline-rail';
import { DocumentReadingSurface } from '@/components/documents/document-reading-surface';
import { EnhancementsPanel } from '@/components/documents/enhancements-panel';
import { MentionTextarea } from '@/components/mention-textarea';
import { MarkdownText } from '@/components/markdown-text';
import { relativeTime as when } from '@/lib/relative-time';
import {
  ChevronRight, Sparkles, MessageSquare, Loader2, Lock, ShieldCheck, Ban, SmilePlus,
  ArrowRight, Radar, Network, Activity, CheckCircle2, Share2, Check, Clock, UserCheck,
  History, ArrowLeft, FileText, GitCommitHorizontal,
  LayoutGrid, ScrollText, Monitor, SlidersHorizontal, GitPullRequestArrow,
} from 'lucide-react';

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

// Aggregated emoji reactions, keyed by emoji (matches the comments API's _reactions_map).
type Reactions = Record<string, { count: number; mine: boolean }>;
interface DocComment {
  id: string; parent_comment_id: string | null; body: string;
  author_username?: string; resolved?: boolean; anchor_text?: string | null;
  line_start?: number | null; line_end?: number | null;
  created_at?: string; reactions?: Reactions;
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

export function DocumentView({ slug, docId }: { slug: string; docId: string }) {
  const { data: doc, loading, error, refetch } = useApi<WorkspaceDoc>(`/workspaces/${slug}/documents/${docId}`);
  const { data: participants, refetch: refetchParticipants } =
    useApi<ParticipantsResp>(`/workspaces/${slug}/documents/${docId}/participants`);
  const { data: reviews, refetch: refetchReviews } =
    useApi<Review[]>(`/workspaces/${slug}/documents/${docId}/reviews`);
  const [tab, setTab] = useState<Tab>('ai');
  const [shareOpen, setShareOpen] = useState(false);
  // "Add to chat" from a text selection → seed the doc's AI chat composer with the quote as a reference.
  const [chatSeed, setChatSeed] = useState<{ text: string; nonce: number } | null>(null);
  // The document mini-map: one dash per section (parsed from the markdown headings), a
  // references/sources heading flagged as the accent-coloured citations marker, and an amber activity
  // dot on any section that carries an unresolved comment. The reading surface injects matching ids.
  const scrollRef = useRef<HTMLDivElement>(null);
  const { data: allComments } = useApi<DocComment[]>(`/workspaces/${slug}/documents/${docId}/comments`);
  const outline: OutlineItem[] = useMemo(() => {
    const md = (doc?.current_revision?.content_text || '').trim();
    const cs = Array.isArray(allComments) ? allComments : [];
    return parseSections(md).map((s) => ({
      id: s.id, label: s.label, kind: s.kind,
      hasActivity: cs.some((c) => !c.resolved && c.anchor_text && s.text.includes(c.anchor_text)),
    }));
  }, [doc?.current_revision?.content_text, allComments]);
  const myCaps = participants?.me?.capabilities ?? [];
  const meName = participants?.me?.username ?? null;
  const canApprove = myCaps.includes('approve');       // human editor who can govern + doc in review
  const canComment = myCaps.includes('comment');       // any reader with access
  const canEdit = myCaps.includes('edit') || myCaps.includes('approve'); // may accept/reject suggestions
  // Who can put the doc into review (open reviews for others / self). Editors + access managers.
  const canRequestReview = myCaps.includes('request_review') || myCaps.includes('edit') || myCaps.includes('manage_sharing');
  const onApprovalChanged = () => { refetchParticipants(); refetchReviews(); refetch(); };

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

  return (
    <div className="flex h-full min-h-0 flex-col bg-background">
      {/* Breadcrumb header */}
      <div className="flex h-14 shrink-0 items-center gap-2 border-b border-border bg-card px-5">
        <Link href={`/workspaces/${slug}/docs`} className="text-[13px] text-muted-foreground hover:text-foreground">Documents</Link>
        {productName && (<><ChevronRight className="h-3.5 w-3.5 text-border" /><span className="text-[13px] text-muted-foreground">{productName}</span></>)}
        {folder && (<><ChevronRight className="h-3.5 w-3.5 text-border" /><span className="text-[13px] text-muted-foreground">{folder}</span></>)}
        <ChevronRight className="h-3.5 w-3.5 text-border" />
        <span className="min-w-0 truncate text-[13.5px] font-semibold">{doc.title || 'Untitled'}</span>
        <div className="ml-auto flex items-center gap-2.5">
          {/* People the doc is shared with + review status (click for Request review / Approve). */}
          <DocPeopleBar
            slug={slug} docId={docId}
            participants={participants} reviews={reviewList} meName={meName}
            canApprove={canApprove} canRequestReview={canRequestReview} approved={approved} revNum={revNum}
            onApprovalChanged={onApprovalChanged}
          />
          {/* Version pill — draft while in review, approved+lock once locked (the design's v{n}). */}
          {revNum != null && (
            <span className={cn('inline-flex h-8 items-center gap-1.5 rounded-[9px] border px-2.5 text-[12px]',
              approved ? 'border-success/40 bg-success/10' : 'border-border bg-card')}>
              {approved && <Lock className="h-3 w-3 text-success" />}
              <span className="font-mono font-semibold">v{revNum}</span>
              <span className={approved ? 'text-success' : 'text-muted-foreground'}>{approved ? 'approved' : (readiness ?? 'draft')}</span>
            </span>
          )}
          {/* Version history — beside the version pill. A popover timeline of every revision: who
              changed it, when, why (the revision summary — incl. comment/suggestion-driven edits),
              and the line-level diff of what changed in each version. */}
          {revNum != null && (
            <Popover>
              <PopoverTrigger asChild>
                <Button variant="outline" size="sm" className="h-8 gap-1.5 px-2.5" title="Version history">
                  <History className="h-3.5 w-3.5" /> History
                </Button>
              </PopoverTrigger>
              <PopoverContent align="end" sideOffset={6} className="w-[560px] max-w-[calc(100vw-2rem)] p-0">
                <DocumentHistory slug={slug} docId={docId} />
              </PopoverContent>
            </Popover>
          )}
          <Button size="sm" className="h-8 gap-1.5 px-3" onClick={() => setShareOpen(true)}>
            <Share2 className="h-3.5 w-3.5" /> Share
          </Button>
        </div>
      </div>

      <WorkspaceShareDialog
        slug={slug}
        target={shareOpen ? { kind: 'document', id: docId, title: doc.title || 'Untitled' } : null}
        onClose={() => setShareOpen(false)}
      />

      <div className="flex min-h-0 flex-1">
        {/* Document body — a card on the canvas, with comments rendered on the document itself. */}
        <div ref={scrollRef} className="min-w-0 flex-1 overflow-y-auto px-6 py-8">
          <div className="mx-auto flex max-w-[860px] gap-4">
            {/* Section + citations mini-map (hidden on narrow viewports), vertically centred in the viewport. */}
            <div className="hidden shrink-0 sm:block" style={{ width: 52 }}>
              <div className="sticky top-1/2 -translate-y-1/2"><DocOutlineRail containerRef={scrollRef} items={outline} /></div>
            </div>
            <div className="min-w-0 flex-1">
            {approved && (
              <div className="mb-4 flex items-center gap-3 rounded-[13px] border border-success/30 bg-success/10 px-4 py-3">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-success text-white"><CheckCircle2 className="h-3.5 w-3.5" /></span>
                <span className="min-w-0 flex-1 text-[13px] leading-[19px] text-success">
                  <span className="font-semibold">All approvals in{revNum != null ? ` — v${revNum} is locked.` : '.'}</span>{' '}
                  Comments are archived; the readiness report tracks what happens next.
                </span>
                <button onClick={() => setTab('readiness')} className="flex shrink-0 items-center gap-1.5 text-[12.5px] font-semibold text-success hover:underline">
                  Next steps <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
            <div className="mb-4 flex flex-wrap items-center gap-2">
              {readiness && <span className={`pill ${readinessPill(doc.readiness)}`}><span className="dot" />{readiness}</span>}
              {doc.is_locked && <span className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[11px] text-muted-foreground"><Lock className="h-3 w-3" /> Locked</span>}
            </div>
            <div className="rounded-[16px] border border-border bg-card p-10 shadow-panel">
              <h1 className="mb-5 text-[28px] font-semibold leading-tight tracking-tight">{doc.title || 'Untitled'}</h1>
              {/* The document body — comments render inline ON the doc, a pending change from a person
                  shows as an Approve/Reject diff card, and selecting text offers Add comment / Add to chat. */}
              {md ? (
                <DocumentReadingSurface
                  slug={slug} docId={docId} md={md}
                  canComment={canComment} canEdit={canEdit} readOnly={approved}
                  onDocChanged={refetch}
                  onAddToChat={(quote) => { setTab('ai'); setChatSeed({ text: quote, nonce: Date.now() }); }}
                />
              ) : html ? (
                <article className="prose prose-sm max-w-none dark:prose-invert" dangerouslySetInnerHTML={{ __html: html }} />
              ) : (
                <p className="py-10 text-sm text-muted-foreground">This document has no content yet.</p>
              )}
            </div>
            {!approved && canComment && (
              <p className="mt-3 flex items-center gap-1.5 px-1 text-[12px] text-muted-foreground">
                <MessageSquare className="h-3.5 w-3.5" /> Highlight any text to add a comment or send it to chat.
              </p>
            )}
            </div>
          </div>
        </div>

        {/* Right rail — AI chat pre-approval; a tabbed workspace once locked. */}
        <aside className="flex w-[352px] shrink-0 flex-col overflow-hidden border-l border-border bg-card">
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
        </aside>
      </div>
    </div>
  );
}

// The header people bar — avatars of everyone the document is shared with, each with a comment-count
// badge and a review status (a green ✓ once they approve, an amber clock while pending), plus a
// click-through popover with the full review status and the controls: Request review (opens the
// picker — leave it empty and you become the sole approver) and Approve / Request changes.
function DocPeopleBar({
  slug, docId, participants, reviews, meName, canApprove, canRequestReview, approved, revNum, onApprovalChanged,
}: {
  slug: string; docId: string; participants?: ParticipantsResp | null;
  reviews: Review[]; meName: string | null;
  canApprove: boolean; canRequestReview: boolean; approved: boolean; revNum?: number;
  onApprovalChanged: () => void;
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

  // No people resolved yet — still let an editor kick off review from a plain button.
  if (names.length === 0) {
    if (!canRequestReview || approved) return null;
    return (
      <>
        <Button size="sm" variant="outline" className="h-8 gap-1.5" onClick={() => setRequestOpen(true)}>
          <UserCheck className="h-3.5 w-3.5" /> Request review
        </Button>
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
          <button title="Sharing & review" className="flex items-center rounded-full p-0.5 transition-colors hover:bg-muted">
            <div className="flex items-center">
              {shown.map((n, i) => {
                const st = latest.get(n); const cc = commentCount(n);
                return (
                  <span key={n} className="relative" style={{ marginLeft: i === 0 ? 0 : -7, zIndex: shown.length - i }}>
                    <span className="flex h-7 w-7 items-center justify-center rounded-full border-2 border-card text-[10px] font-semibold text-white" style={{ background: avatarColor(n) }}>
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
                <span className="ml-[-7px] flex h-7 w-7 items-center justify-center rounded-full border-2 border-card bg-muted text-[10px] font-semibold text-muted-foreground">+{extra}</span>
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
                  <span className="flex h-6 w-6 items-center justify-center rounded-full text-[9px] font-semibold text-white" style={{ background: avatarColor(n) }}>{initials(n)}</span>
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

  const start = async () => {
    setStarting(true);
    try {
      const s = await apiFetch<{ id: string }>(`/workspaces/${slug}/chat-sessions`, { method: 'POST', body: '{}' });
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
    return <SessionChat slug={slug} sessionId={sessionId} boundDocId={docId} onSpecEdited={onApplied} seedReference={seedReference} />;
  }
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center">
      <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary"><Sparkles className="h-6 w-6" /></span>
      <p className="text-sm text-muted-foreground">Chat with Ramanaos about this document — draft, refine, or scan it, right here.</p>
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
// nest (arbitrary depth), mirroring line-comments-view's CommentCard in a compact card styling.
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
      <div className={cn('rounded-[10px] border border-border bg-card p-2.5', c.resolved && 'opacity-60')}>
        <div className="mb-1 flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
          <span className="flex h-5 w-5 items-center justify-center rounded-full text-[8.5px] font-semibold text-white" style={{ background: avatarColor(c.author_username || '?') }}>
            {initials(c.author_username)}
          </span>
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

// Reaction chips + an add-reaction picker (compact variant of line-comments-view's ReactionBar).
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
// payload (no line anchor) — confirmed against the live API — so we can add a comment without a line
// selection.
function TopLevelComposer({ slug, onSubmit }: { slug: string; onSubmit: (body: string) => Promise<void> }) {
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!draft.trim() || busy) return;
    setBusy(true);
    try { await onSubmit(draft.trim()); setDraft(''); } finally { setBusy(false); }
  };
  return (
    <div className="rounded-[12px] border border-border bg-card p-2.5">
      <MentionTextarea slug={slug} value={draft} onChange={(e) => setDraft(e.target.value)} rows={2}
        placeholder="Comment or @mention…" className="text-sm" />
      <div className="mt-1 flex justify-end">
        <Button size="sm" className="h-8 px-3 text-xs" onClick={submit} disabled={busy || !draft.trim()}>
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

interface HistoryRevision {
  id: string;
  revision_number: number;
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

function DocumentHistory({ slug, docId }: { slug: string; docId: string }) {
  const { data, loading, error } = useApi<DocWithRevisions>(`/workspaces/${slug}/documents/${docId}`);
  const revisions = useMemo(() => data?.revisions ?? [], [data]);
  const currentId = data?.current_revision?.id;
  const currentText = data?.current_revision?.content_text || '';
  const base = `/workspaces/${slug}/documents/${docId}`;

  const [selected, setSelected] = useState<HistoryRevision | null>(null);
  const [mode, setMode] = useState<'diff' | 'full'>('diff'); // "Changes" vs "Full text"
  const cache = useRef<Map<string, string>>(new Map());
  const [selText, setSelText] = useState<string | null>(null);
  const [prevText, setPrevText] = useState<string>('');
  const [busy, setBusy] = useState(false);

  // The revision immediately before the selected one (by number) — the diff's base ("what changed").
  const prevOf = (rev: HistoryRevision): HistoryRevision | null =>
    revisions
      .filter((r) => r.revision_number < rev.revision_number)
      .sort((a, b) => b.revision_number - a.revision_number)[0] ?? null;

  const fetchText = async (rev: HistoryRevision): Promise<string> => {
    if (rev.id === currentId) return currentText;
    const hit = cache.current.get(rev.id);
    if (hit != null) return hit;
    const r = await apiFetch<{ content_text?: string }>(`${base}/revisions/${rev.id}`);
    const t = r.content_text || '';
    cache.current.set(rev.id, t);
    return t;
  };

  useEffect(() => {
    if (!selected) { setSelText(null); setPrevText(''); return; }
    let cancelled = false;
    setBusy(true);
    const prev = prevOf(selected);
    Promise.all([fetchText(selected), prev ? fetchText(prev) : Promise.resolve('')])
      .then(([s, p]) => { if (!cancelled) { setSelText(s); setPrevText(p); } })
      .catch(() => { if (!cancelled) { setSelText(''); setPrevText(''); } })
      .finally(() => { if (!cancelled) setBusy(false); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected?.id]);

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
            rev={selected} prev={prevOf(selected)} mode={mode} setMode={setMode}
            busy={busy} selText={selText} prevText={prevText}
          />
        ) : (
          <ul className="divide-y divide-border">
            {revisions.map((rev) => {
              const feedback = isFeedbackDriven(rev.summary);
              return (
                <li key={rev.id}>
                  <button
                    type="button"
                    onClick={() => { setSelected(rev); setMode('diff'); }}
                    className="flex w-full items-start gap-3 px-3.5 py-2.5 text-left hover:bg-accent/60"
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
                        {feedback && (
                          <span className="inline-flex items-center gap-1 rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary">
                            <MessageSquare className="h-2.5 w-2.5" /> From feedback
                          </span>
                        )}
                      </span>
                    </span>
                    <ChevronRight className="mt-1.5 h-3.5 w-3.5 shrink-0 text-muted-foreground/60" />
                  </button>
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
  rev, prev, mode, setMode, busy, selText, prevText,
}: {
  rev: HistoryRevision; prev: HistoryRevision | null;
  mode: 'diff' | 'full'; setMode: (m: 'diff' | 'full') => void;
  busy: boolean; selText: string | null; prevText: string;
}) {
  const rows = useMemo(
    () => (selText == null ? [] : lineDiff(prevText, selText)),
    [prevText, selText],
  );
  const added = rows.filter((r) => r.t === 'add').length;
  const removed = rows.filter((r) => r.t === 'del').length;
  const feedback = isFeedbackDriven(rev.summary);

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
            <span className="text-muted-foreground">{prev ? `vs v${prev.revision_number}` : 'first version'}</span>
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
            <div className="mb-1.5 text-[11px] text-muted-foreground">Initial version — no earlier version to compare against.</div>
            <pre className="whitespace-pre-wrap break-words font-mono text-[11.5px] leading-relaxed">{selText || ' '}</pre>
          </div>
        ) : added === 0 && removed === 0 ? (
          <div className="rounded-[8px] border border-border bg-card p-2.5 text-[12px] text-muted-foreground">No text changes in this version.</div>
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
