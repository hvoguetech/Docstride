'use client';

// Spec-pane action toolbar (contextual — lives in the Builder's Spec tab, atlas #447 follow-up).
// ONE compact row: the readiness stage's primary action (ReadinessControls), a "Review ▾" menu
// (request / submit / add comment / show threads), an AI-review toggle, and Share. The threads and
// AI-review panels open BELOW the row. Absorbs the former spec-review-comments so the whole review
// surface is a single cohesive control instead of a stack of always-visible buttons.

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { useCurrentUser } from '@/lib/use-current-user';
import { queryKeys } from '@/lib/query-keys';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import { ChevronDown, Users, CheckCircle2, MessageSquare, Loader2, History, Paperclip, X } from 'lucide-react';
import { toast } from 'sonner';
import { relativeTime } from '@/lib/relative-time';
import { MentionTextarea } from '@/components/mention-textarea';
import { MarkdownText } from '@/components/markdown-text';
import { ShareDialog } from '../[owner]/[repo]/docs/[docId]/share-dialog';
import { WorkspaceShareDialog } from '../documents/share-dialog';
import { SpecReviewPanel } from '../[owner]/[repo]/docs/[docId]/spec-review-panel';
import { SpecHistory } from './spec-history';
import { AttachmentUploader, type UploadedAttachment } from '@/components/attachments/attachment-uploader';

interface ApiDoc {
  id: string;
  title?: string | null;
  readiness?: string | null;
  is_locked?: boolean;
  locked_by_username?: string | null;
  lock_reason?: string | null;
  current_revision?: { revision_number?: number } | null;
}
interface Review { id: string; reviewer_username: string; status: string; body?: string | null; }
interface DocComment { id: string; body: string; section_ref?: string | null; author_username: string; resolved: boolean; resolved_by_username?: string | null; resolved_at?: string | null; created_at?: string | null; line_start?: number | null; line_end?: number | null; attachments?: { id: string; filename: string; url?: string; is_image?: boolean }[]; }

export function SpecActions({ owner, repo, docId, slug, annotate, onAnnotateChange, openAiReviewSignal }: { owner?: string; repo?: string; docId: string; slug?: string; annotate?: boolean; onAnnotateChange?: (v: boolean) => void; openAiReviewSignal?: number }) {
  const qc = useQueryClient();
  // Repo-less (workspace) specs post to the workspace-scoped doc routes; repo specs to the repo
  // routes. Both expose the same reviews/comments/revisions contract — specs are repo-independent.
  const wsMode = !!slug && (!owner || !repo);
  const base = wsMode ? `/workspaces/${slug}/documents/${docId}` : `/repos/${owner}/${repo}/documents/${docId}`;
  // Reuse the repo doc caches when repo-scoped; a stable workspace-keyed tuple otherwise.
  const kDetail = wsMode ? ['ws-doc', slug, docId, 'detail'] : queryKeys.docs.detail(owner!, repo!, docId);
  const kReviews = wsMode ? ['ws-doc', slug, docId, 'reviews'] : queryKeys.docs.reviews(owner!, repo!, docId);
  const kComments = wsMode ? ['ws-doc', slug, docId, 'comments'] : queryKeys.docs.comments(owner!, repo!, docId);
  // Shares the doc page's caches so readiness transitions / comment changes refresh in place.
  const { data: doc } = useApiQuery<ApiDoc>(kDetail, base);
  const { data: reviews } = useApiQuery<Review[]>(kReviews, `${base}/reviews`);
  const { data: comments } = useApiQuery<DocComment[]>(kComments, `${base}/comments`);
  const revisionNumber = doc?.current_revision?.revision_number ?? 0;
  const refetchReviews = () => qc.invalidateQueries({ queryKey: kReviews });
  const refetchComments = () => qc.invalidateQueries({ queryKey: kComments });
  // Repo-less Share is the workspace share dialog (controlled) — open state lives here.
  const [wsShareOpen, setWsShareOpen] = useState(false);

  const [showThreads, setShowThreads] = useState(false);
  const [showAiReview, setShowAiReview] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [showRequest, setShowRequest] = useState(false);
  const [showSubmit, setShowSubmit] = useState(false);
  const [showComment, setShowComment] = useState(false);
  const [reviewers, setReviewers] = useState('');
  const [requestMessage, setRequestMessage] = useState('');
  const [requesting, setRequesting] = useState(false);
  const [decision, setDecision] = useState<'approved' | 'changes_requested'>('approved');
  const [reviewBody, setReviewBody] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [commentBody, setCommentBody] = useState('');
  const [commentSection, setCommentSection] = useState('');
  const [commentAttachments, setCommentAttachments] = useState<UploadedAttachment[]>([]);
  const [addingComment, setAddingComment] = useState(false);
  // Readiness gate, folded into the Review menu (no bold standalone button).
  const [showRequestChanges, setShowRequestChanges] = useState(false);
  const [changeReason, setChangeReason] = useState('');

  // Show ALL comments in the threads list — line-anchored or not — so comments are visible even
  // for specs that were never annotated.
  const allComments = comments || [];
  const total = (reviews || []).length + allComments.length;
  const r = doc?.readiness ?? 'draft';
  // "Submit review" is only meaningful for a requested reviewer — request-review creates a
  // (pending) review row per reviewer, so I'm a reviewer iff I appear in the reviews list.
  const { user } = useCurrentUser();
  const iAmReviewer = (reviews || []).some((rv) => rv.reviewer_username === user?.username);
  // AI review has no toolbar button — it's the /aireview command. The composer bumps this signal to
  // open the panel here (below the Spec toolbar), same as /plan opens the Plan tab.
  useEffect(() => { if (openAiReviewSignal) setShowAiReview(true); }, [openAiReviewSignal]);

  const runReadiness = async (action: string, extra?: Record<string, unknown>) => {
    try {
      await apiFetch(`${base}/${action}`, { method: 'POST', ...(extra ? { body: JSON.stringify(extra) } : {}) });
      qc.invalidateQueries({ queryKey: kDetail });
      if (!wsMode) qc.invalidateQueries({ queryKey: queryKeys.docs.all(owner!, repo!) });
      toast.success('Readiness updated');
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Update failed'); }
  };

  const requestReview = async () => {
    setRequesting(true);
    try {
      const usernames = reviewers.split(',').map((u) => u.trim()).filter(Boolean);
      await apiFetch(`${base}/request-review`, { method: 'POST', body: JSON.stringify({ reviewer_usernames: usernames, message: requestMessage || null }) });
      setShowRequest(false); setReviewers(''); setRequestMessage(''); refetchReviews(); toast.success('Review requested');
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Request review failed'); } finally { setRequesting(false); }
  };
  const submitReview = async () => {
    setSubmitting(true);
    try {
      await apiFetch(`${base}/reviews`, { method: 'POST', body: JSON.stringify({ status: decision, body: reviewBody || null, revision_number: revisionNumber }) });
      setShowSubmit(false); setReviewBody(''); setDecision('approved'); refetchReviews(); toast.success('Review submitted');
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Submit review failed'); } finally { setSubmitting(false); }
  };
  const addComment = async () => {
    setAddingComment(true);
    try {
      await apiFetch(`${base}/comments`, { method: 'POST', body: JSON.stringify({ body: commentBody, section_ref: commentSection || null, revision_number: revisionNumber, attachment_ids: commentAttachments.map((a) => a.id) }) });
      setShowComment(false); setCommentBody(''); setCommentSection(''); setCommentAttachments([]); refetchComments(); toast.success('Comment added');
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Add comment failed'); } finally { setAddingComment(false); }
  };
  const toggleResolve = async (id: string) => {
    try { await apiFetch(`${base}/comments/${id}/resolve`, { method: 'PATCH' }); refetchComments(); refetchReviews(); }
    catch (e) { toast.error(e instanceof Error ? e.message : 'Toggle resolve failed'); }
  };

  return (
    <div className="mb-3 space-y-2 border-b pb-3">
      {/* One compact row: Review menu (readiness + reviewer actions) · AI review · Share. */}
      <div className="flex flex-wrap items-center gap-1.5">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button size="sm" variant="outline">
              <MessageSquare className="mr-1.5 h-3.5 w-3.5" /> Review
              {total > 0 && <span className="ml-1 text-muted-foreground">({total})</span>}
              <ChevronDown className="ml-1 h-3.5 w-3.5 opacity-60" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            {/* Readiness gate + reviewer workflow are repo-scoped — omitted for repo-less specs, which
                keep the collaborative core (comment + threads). */}
            {!wsMode && r === 'draft' && <DropdownMenuItem onClick={() => runReadiness('submit-for-review')}>Submit for review</DropdownMenuItem>}
            {!wsMode && r === 'in_review' && <DropdownMenuItem onClick={() => runReadiness('approve')}><CheckCircle2 className="mr-2 h-4 w-4" /> Approve</DropdownMenuItem>}
            {!wsMode && r === 'in_review' && <DropdownMenuItem onClick={() => setShowRequestChanges(true)}>Request changes</DropdownMenuItem>}
            {!wsMode && r === 'needs_rework' && <DropdownMenuItem onClick={() => runReadiness('resume-editing')}>Resume editing</DropdownMenuItem>}
            {!wsMode && (r === 'draft' || r === 'in_review' || r === 'needs_rework') && <DropdownMenuSeparator />}
            {!wsMode && <DropdownMenuItem onClick={() => setShowRequest(true)}><Users className="mr-2 h-4 w-4" /> Request review</DropdownMenuItem>}
            {/* Submit a review verdict only when I've actually been asked to review this spec. */}
            {!wsMode && iAmReviewer && <DropdownMenuItem onClick={() => setShowSubmit(true)}><CheckCircle2 className="mr-2 h-4 w-4" /> Submit review</DropdownMenuItem>}
            <DropdownMenuItem onClick={() => setShowComment(true)}><MessageSquare className="mr-2 h-4 w-4" /> Add comment</DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem onClick={() => setShowThreads((v) => !v)}>
              {showThreads ? 'Hide' : 'Show'} comments{total > 0 ? ` (${total})` : ''}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        {/* History + Annotate are secondary view toggles → small icon-only (AI review moved into the
            Review ▾ menu above). */}
        <Button size="sm" className="h-8 w-8 p-0" variant={showHistory ? 'secondary' : 'ghost'}
          onClick={() => setShowHistory((v) => !v)} title="Version history & diff">
          <History className="h-4 w-4" />
        </Button>
        {onAnnotateChange && (
          <Button size="sm" className="h-8 w-8 p-0" variant={annotate ? 'secondary' : 'ghost'}
            onClick={() => onAnnotateChange(!annotate)}
            title={annotate ? 'Exit line comments' : 'Line-by-line comments on the spec'}>
            <MessageSquare className="h-4 w-4" />
          </Button>
        )}
        {wsMode ? (
          <>
            <Button size="sm" variant="outline" onClick={() => setWsShareOpen(true)}>Share</Button>
            <WorkspaceShareDialog
              slug={slug!}
              target={wsShareOpen ? { kind: 'document', id: docId, title: doc?.title || 'this spec' } : null}
              onClose={() => setWsShareOpen(false)}
            />
          </>
        ) : (
          <ShareDialog owner={owner!} repo={repo!} docId={docId} />
        )}
      </div>

      {/* All comments in one place (reviews shown as verdicts; every inline/doc comment listed
          once — /comments already includes review-linked ones). Opened from Review ▾. */}
      {showThreads && (
        <div className="max-h-72 space-y-2 overflow-y-auto">
          {(reviews || []).map((rv) => (
            <div key={rv.id} className="rounded-md border p-2 text-sm">
              <div className="flex items-center gap-2 text-xs text-muted-foreground">
                <span className="font-medium text-foreground">{rv.reviewer_username}</span>
                <span className={rv.status === 'approved' ? 'text-emerald-600' : rv.status === 'changes_requested' ? 'text-amber-600' : ''}>{rv.status.replace('_', ' ')}</span>
              </div>
              {rv.body && <div className="mt-0.5 whitespace-pre-wrap">{rv.body}</div>}
            </div>
          ))}
          {allComments.map((c) => {
            const where = c.line_start != null
              ? `lines ${c.line_start}${c.line_end && c.line_end !== c.line_start ? `–${c.line_end}` : ''}`
              : (c.section_ref || '');
            return (
              <div key={c.id} className="flex items-start gap-2 rounded-md border p-2 text-sm">
                <Checkbox checked={c.resolved} onCheckedChange={() => toggleResolve(c.id)} className="mt-0.5" />
                <div className="min-w-0 flex-1">
                  <div className="text-xs text-muted-foreground">
                    {c.author_username}{where ? ` · ${where}` : ''}
                    {c.created_at && (
                      <span title={relativeTime(c.created_at).abs}>{' · '}{relativeTime(c.created_at).rel}</span>
                    )}
                    {c.resolved && (
                      <span className="text-emerald-600 dark:text-emerald-500" title={relativeTime(c.resolved_at).abs}>
                        {' · '}resolved{c.resolved_by_username ? ` by ${c.resolved_by_username}` : ''}
                        {relativeTime(c.resolved_at).rel ? ` ${relativeTime(c.resolved_at).rel}` : ''}
                      </span>
                    )}
                  </div>
                  <MarkdownText content={c.body} className={c.resolved ? 'text-muted-foreground line-through' : ''} />
                  {c.attachments && c.attachments.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {c.attachments.map((a) => (
                        <a key={a.id} href={a.url} target="_blank" rel="noreferrer"
                           className="inline-flex items-center gap-1 rounded border bg-muted px-1.5 py-0.5 text-[11px] hover:bg-accent">
                          <Paperclip className="h-3 w-3" /> {a.filename}
                        </a>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
          {total === 0 && <p className="text-xs text-muted-foreground">No reviews or comments yet.</p>}
        </div>
      )}

      {showAiReview && !wsMode && (
        <div className="max-h-72 overflow-y-auto rounded-md border p-2">
          <div className="mb-1 flex items-center justify-between">
            <span className="text-xs font-medium text-muted-foreground">AI review</span>
            <button type="button" onClick={() => setShowAiReview(false)}
              className="rounded p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground" title="Hide">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          <SpecReviewPanel owner={owner!} repo={repo!} docId={docId} />
        </div>
      )}

      {showHistory && <SpecHistory owner={owner} repo={repo} slug={slug} docId={docId} />}

      {/* Dialogs */}
      <Dialog open={showRequest} onOpenChange={setShowRequest}>
        <DialogContent>
          <DialogHeader><DialogTitle>Request Review</DialogTitle></DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="reviewers">Reviewers (comma-separated usernames)</Label>
              <Input id="reviewers" value={reviewers} onChange={(e) => setReviewers(e.target.value)} placeholder="alice, bob" />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="request-msg">Message (optional)</Label>
              <Textarea id="request-msg" value={requestMessage} onChange={(e) => setRequestMessage(e.target.value)} rows={3} />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowRequest(false)}>Cancel</Button>
            <Button onClick={requestReview} disabled={requesting || !reviewers.trim()}>{requesting ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Request'}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={showSubmit} onOpenChange={setShowSubmit}>
        <DialogContent>
          <DialogHeader><DialogTitle>Submit Review</DialogTitle></DialogHeader>
          <div className="space-y-3">
            <RadioGroup value={decision} onValueChange={(v) => setDecision(v as 'approved' | 'changes_requested')}>
              <div className="flex items-center gap-2"><RadioGroupItem value="approved" id="review-approve" /><Label htmlFor="review-approve">Approve</Label></div>
              <div className="flex items-center gap-2"><RadioGroupItem value="changes_requested" id="review-changes" /><Label htmlFor="review-changes">Request changes</Label></div>
            </RadioGroup>
            <Textarea value={reviewBody} onChange={(e) => setReviewBody(e.target.value)} rows={4} placeholder="Review notes (optional)" />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowSubmit(false)}>Cancel</Button>
            <Button onClick={submitReview} disabled={submitting}>{submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Submit review'}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={showComment} onOpenChange={setShowComment}>
        <DialogContent>
          <DialogHeader><DialogTitle>Add Comment</DialogTitle></DialogHeader>
          <div className="space-y-3">
            {/* @mentions + attachments are repo-scoped services; repo-less specs get a plain comment box. */}
            {wsMode ? (
              <Textarea value={commentBody} onChange={(e) => setCommentBody(e.target.value)} rows={4} placeholder="Your comment…" autoFocus />
            ) : (
              <MentionTextarea owner={owner!} repo={repo!} value={commentBody} onChange={(e) => setCommentBody(e.target.value)} rows={4} placeholder="Your comment… @ people, issues, docs · # issues" autoFocus />
            )}
            <div className="space-y-1.5">
              <Label htmlFor="comment-section">Section (optional)</Label>
              <Input id="comment-section" value={commentSection} onChange={(e) => setCommentSection(e.target.value)} placeholder="e.g. Section 2: OAuth" />
            </div>
            {!wsMode && <AttachmentUploader owner={owner!} repo={repo!} value={commentAttachments} onChange={setCommentAttachments} />}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => { setShowComment(false); setCommentAttachments([]); }}>Cancel</Button>
            <Button onClick={addComment} disabled={addingComment || (!commentBody.trim() && commentAttachments.length === 0)}>{addingComment ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Add comment'}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={showRequestChanges} onOpenChange={setShowRequestChanges}>
        <DialogContent>
          <DialogHeader><DialogTitle>Request Changes</DialogTitle></DialogHeader>
          <Textarea value={changeReason} onChange={(e) => setChangeReason(e.target.value)} rows={4} placeholder="What needs to change before this can be approved?" autoFocus />
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowRequestChanges(false)}>Cancel</Button>
            <Button onClick={async () => { await runReadiness('request-changes', { reason: changeReason }); setShowRequestChanges(false); setChangeReason(''); }} disabled={!changeReason.trim()}>Request changes</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
