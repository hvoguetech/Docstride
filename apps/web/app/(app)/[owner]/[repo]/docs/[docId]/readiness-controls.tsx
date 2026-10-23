'use client';

import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { queryKeys } from '@/lib/query-keys';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { Badge } from '@/components/ui/badge';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import {
  Lock,
  Send,
  CheckCircle2,
  XCircle,
  RotateCcw,
  AlertTriangle,
  Loader2,
  ShieldCheck,
  UserCheck,
} from 'lucide-react';

// --- Readiness lifecycle (human-owned gate) ---
// draft | in_review | needs_rework | agent_ready | in_progress | done
export type Readiness =
  | 'draft'
  | 'in_review'
  | 'needs_rework'
  | 'agent_ready'
  | 'in_progress'
  | 'done';

interface ReadinessMeta {
  label: string;
  // Tailwind classes for the badge (light + dark)
  badge: string;
  icon: typeof Lock;
}

const READINESS_META: Record<Readiness, ReadinessMeta> = {
  draft: {
    label: 'Draft',
    badge:
      'border-slate-300 bg-slate-100 text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300',
    icon: RotateCcw,
  },
  in_review: {
    label: 'In Review',
    badge:
      'border-blue-300 bg-blue-100 text-blue-700 dark:border-blue-600 dark:bg-blue-950 dark:text-blue-300',
    icon: UserCheck,
  },
  needs_rework: {
    label: 'Needs Rework',
    badge:
      'border-amber-300 bg-amber-100 text-amber-800 dark:border-amber-600 dark:bg-amber-950 dark:text-amber-300',
    icon: AlertTriangle,
  },
  agent_ready: {
    label: 'Agent Ready',
    badge:
      'border-emerald-300 bg-emerald-100 text-emerald-800 dark:border-emerald-600 dark:bg-emerald-950 dark:text-emerald-300',
    icon: ShieldCheck,
  },
  in_progress: {
    label: 'In Progress',
    badge:
      'border-violet-300 bg-violet-100 text-violet-800 dark:border-violet-600 dark:bg-violet-950 dark:text-violet-300',
    icon: Lock,
  },
  done: {
    label: 'Done',
    badge:
      'border-green-300 bg-green-100 text-green-800 dark:border-green-600 dark:bg-green-950 dark:text-green-300',
    icon: CheckCircle2,
  },
};

function normalizeReadiness(value?: string | null): Readiness {
  if (value && value in READINESS_META) return value as Readiness;
  return 'draft';
}

// --- Color-coded readiness badge ---
export function ReadinessBadge({ readiness }: { readiness?: string | null }) {
  const r = normalizeReadiness(readiness);
  const meta = READINESS_META[r];
  const Icon = meta.icon;
  return (
    <Badge
      variant="outline"
      className={`gap-1 text-[11px] font-semibold ${meta.badge}`}
      title={`Spec readiness: ${meta.label}`}
    >
      <Icon className="h-3 w-3" />
      {meta.label}
    </Badge>
  );
}

interface ReadinessControlsProps {
  owner: string;
  repo: string;
  docId: string;
  readiness?: string | null;
  isLocked?: boolean;
  lockedByUsername?: string | null;
  lockReason?: string | null;
  // Linked issue an agent is working — enables the agent "Report blocker" action.
  issueNumber?: number | null;
  // Smaller card and buttons (Submit for review, Approve, …) — used where the doc view is compact.
  compact?: boolean;
}

// --- Readiness gate controls (transitions + locked accountability banner) ---
export function ReadinessControls({
  owner,
  repo,
  docId,
  readiness,
  isLocked,
  lockedByUsername,
  lockReason,
  issueNumber,
  compact = false,
}: ReadinessControlsProps) {
  const r = normalizeReadiness(readiness);
  const queryClient = useQueryClient();

  const [actionError, setActionError] = useState<string | null>(null);
  const [showRequestChanges, setShowRequestChanges] = useState(false);
  const [reason, setReason] = useState('');
  const [showReportBlocker, setShowReportBlocker] = useState(false);
  const [blockerReason, setBlockerReason] = useState('');

  const base = `/repos/${owner}/${repo}/documents/${docId}`;

  function invalidate() {
    // Re-fetch the document so readiness/lock state reflects the transition.
    queryClient.invalidateQueries({ queryKey: queryKeys.docs.detail(owner, repo, docId) });
    queryClient.invalidateQueries({ queryKey: queryKeys.docs.all(owner, repo) });
  }

  const submitForReview = useMutation({
    mutationFn: () => apiFetch(`${base}/submit-for-review`, { method: 'POST' }),
    onMutate: () => setActionError(null),
    onSuccess: invalidate,
    onError: (e: any) => setActionError(e.message || 'Submit failed'),
  });

  const approve = useMutation({
    mutationFn: () => apiFetch(`${base}/approve`, { method: 'POST' }),
    onMutate: () => setActionError(null),
    onSuccess: invalidate,
    onError: (e: any) => setActionError(e.message || 'Approve failed'),
  });

  const requestChanges = useMutation({
    mutationFn: (body: { reason: string }) =>
      apiFetch(`${base}/request-changes`, {
        method: 'POST',
        body: JSON.stringify(body),
      }),
    onMutate: () => setActionError(null),
    onSuccess: () => {
      setShowRequestChanges(false);
      setReason('');
      invalidate();
    },
    onError: (e: any) => setActionError(e.message || 'Request changes failed'),
  });

  const resumeEditing = useMutation({
    mutationFn: () => apiFetch(`${base}/resume-editing`, { method: 'POST' }),
    onMutate: () => setActionError(null),
    onSuccess: invalidate,
    onError: (e: any) => setActionError(e.message || 'Resume editing failed'),
  });

  // Agent execution action (not a human accountability gate): the agent flags an
  // inadequate spec, which bounces it back to the PM and releases the locks.
  const reportBlocker = useMutation({
    mutationFn: (body: { reason: string }) =>
      apiFetch(
        `/repos/${owner}/${repo}/agent/report-blocker?issue_number=${issueNumber}`,
        { method: 'POST', body: JSON.stringify(body) }
      ),
    onMutate: () => setActionError(null),
    onSuccess: () => {
      setShowReportBlocker(false);
      setBlockerReason('');
      invalidate();
    },
    onError: (e: any) => setActionError(e.message || 'Report blocker failed'),
  });

  const anyPending =
    submitForReview.isPending ||
    approve.isPending ||
    requestChanges.isPending ||
    resumeEditing.isPending ||
    reportBlocker.isPending;

  const locked = r === 'agent_ready' || r === 'in_progress';

  return (
    <div className="space-y-3">
      {/* Gate header: badge + contextual actions */}
      <div
        className={cn(
          'flex flex-wrap items-center justify-between gap-2 rounded-lg border bg-muted/30',
          compact ? 'px-3 py-2' : 'px-4 py-3',
        )}
      >
        <div className="flex items-center gap-2">
          <span className="text-xs font-medium text-muted-foreground">
            Spec readiness
          </span>
          <ReadinessBadge readiness={r} />
        </div>

        <div
          className={cn(
            'flex flex-wrap items-center gap-2',
            // compact: shrink every action button (and its icon) in this row
            compact && '[&_button]:h-7 [&_button]:px-2.5 [&_button]:text-xs [&_button_svg]:h-3.5 [&_button_svg]:w-3.5',
          )}
        >
          {/* draft -> submit for review (PM) */}
          {r === 'draft' && (
            <Button
              size="sm"
              onClick={() => submitForReview.mutate()}
              disabled={anyPending}
            >
              {submitForReview.isPending ? (
                <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />
              ) : (
                <Send className="h-4 w-4 mr-1.5" />
              )}
              Submit for review
            </Button>
          )}

          {/* in_review -> approve / request changes (HUMAN engineer only) */}
          {r === 'in_review' && (
            <>
              <span className="hidden sm:inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                <UserCheck className="h-3.5 w-3.5" />
                Human engineer sign-off
              </span>
              <Button
                size="sm"
                className="bg-emerald-600 hover:bg-emerald-700 text-white"
                onClick={() => approve.mutate()}
                disabled={anyPending}
                title="Approve as the accountable human engineer — locks and freezes the spec"
              >
                {approve.isPending ? (
                  <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />
                ) : (
                  <CheckCircle2 className="h-4 w-4 mr-1.5" />
                )}
                Approve
              </Button>
              <Button
                size="sm"
                variant="outline"
                onClick={() => setShowRequestChanges(true)}
                disabled={anyPending}
                title="Bounce the spec back to the PM as the accountable human engineer"
              >
                <XCircle className="h-4 w-4 mr-1.5" />
                Request changes
              </Button>
            </>
          )}

          {/* needs_rework -> resume editing (PM) */}
          {r === 'needs_rework' && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => resumeEditing.mutate()}
              disabled={anyPending}
            >
              {resumeEditing.isPending ? (
                <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />
              ) : (
                <RotateCcw className="h-4 w-4 mr-1.5" />
              )}
              Resume editing
            </Button>
          )}
        </div>
      </div>

      {/* API error surface (422 AC-bar, 423 gate, 409 conflict) */}
      {actionError && (
        <div className="flex items-start gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0" />
          <span>{actionError}</span>
        </div>
      )}

      {/* Locked banner — agent_ready / in_progress. Human accountability is made legible. */}
      {locked && (
        <div className="rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-3 text-sm text-emerald-900 dark:border-emerald-700 dark:bg-emerald-950 dark:text-emerald-200">
          <div className="flex items-center gap-2 font-medium">
            <Lock className="h-4 w-4 shrink-0" />
            {r === 'in_progress'
              ? 'Locked & frozen — an agent is working against this approved spec.'
              : 'Locked & frozen — approved and ready for an agent to claim.'}
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-2 pl-6">
            <span className="inline-flex items-center gap-1.5 rounded-md border border-emerald-300 bg-white/60 px-2 py-0.5 text-xs font-semibold dark:border-emerald-700 dark:bg-emerald-900/40">
              <UserCheck className="h-3.5 w-3.5" />
              Approved by {lockedByUsername || 'a human engineer'}
            </span>
            {lockReason && (
              <span className="text-xs text-emerald-800/90 dark:text-emerald-300/90">
                {lockReason}
              </span>
            )}
          </div>
          <p className="mt-2 pl-6 text-[11px] text-emerald-800/80 dark:text-emerald-300/80">
            Editing is disabled while locked. Accountability for this sign-off
            sits with the named human engineer above.
          </p>

          {/* Agent execution action: the working agent can flag an inadequate spec.
              This bounces it back to the PM (needs_rework) and releases the locks. */}
          {r === 'in_progress' && issueNumber != null && (
            <div className="mt-3 flex items-center gap-2 pl-6">
              <Button
                size="sm"
                variant="outline"
                className="border-amber-400 text-amber-800 hover:bg-amber-100 dark:border-amber-600 dark:text-amber-300"
                onClick={() => setShowReportBlocker(true)}
                disabled={anyPending}
                title="Agent action: flag this spec as inadequate and bounce it back to the PM"
              >
                <AlertTriangle className="h-4 w-4 mr-1.5" />
                Report blocker
              </Button>
              <span className="text-[11px] text-emerald-800/70 dark:text-emerald-300/70">
                Agent action — bounces the spec back to the PM for rework.
              </span>
            </div>
          )}
        </div>
      )}

      {/* Request changes dialog (reason required) */}
      <Dialog open={showRequestChanges} onOpenChange={setShowRequestChanges}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Request changes</DialogTitle>
            <DialogDescription>
              Bounce this spec back to the PM as the accountable human engineer.
              The reason is recorded against the spec.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2">
            <Label htmlFor="request-changes-reason">Reason</Label>
            <Textarea
              id="request-changes-reason"
              placeholder="What needs to change before this spec is agent-ready?"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={4}
            />
            {actionError && (
              <p className="text-xs text-red-600 dark:text-red-400">
                {actionError}
              </p>
            )}
          </div>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setShowRequestChanges(false)}
              disabled={requestChanges.isPending}
            >
              Cancel
            </Button>
            <Button
              onClick={() => requestChanges.mutate({ reason: reason.trim() })}
              disabled={requestChanges.isPending || !reason.trim()}
            >
              {requestChanges.isPending ? (
                <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />
              ) : (
                <XCircle className="h-4 w-4 mr-1.5" />
              )}
              Request changes
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Report blocker dialog (agent flags an inadequate spec; reason required) */}
      <Dialog open={showReportBlocker} onOpenChange={setShowReportBlocker}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Report blocker</DialogTitle>
            <DialogDescription>
              Flag this spec as inadequate for implementation. It bounces back to
              the PM (needs rework) and the locks are released. The reason is
              recorded against the spec.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2">
            <Label htmlFor="report-blocker-reason">Reason</Label>
            <Textarea
              id="report-blocker-reason"
              placeholder="What is missing or ambiguous that blocks implementation?"
              value={blockerReason}
              onChange={(e) => setBlockerReason(e.target.value)}
              rows={4}
            />
            {actionError && (
              <p className="text-xs text-red-600 dark:text-red-400">
                {actionError}
              </p>
            )}
          </div>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setShowReportBlocker(false)}
              disabled={reportBlocker.isPending}
            >
              Cancel
            </Button>
            <Button
              onClick={() => reportBlocker.mutate({ reason: blockerReason.trim() })}
              disabled={reportBlocker.isPending || !blockerReason.trim()}
            >
              {reportBlocker.isPending ? (
                <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />
              ) : (
                <AlertTriangle className="h-4 w-4 mr-1.5" />
              )}
              Report blocker
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
