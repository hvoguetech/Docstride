'use client';

import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { AlertTriangle, Loader2, Unlock } from 'lucide-react';
import {
  splitRepoSlug,
  type FleetRun,
  type ForceReleaseLockResponse,
} from './types';

interface ForceReleaseDialogProps {
  /** The stuck run whose issue claim-lock should be released. */
  run: FleetRun | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Invoked after a successful release so the caller can invalidate the query. */
  onReleased: () => void;
}

/**
 * Confirm dialog for the owner/admin "Force release lock" action (nhi.12).
 *
 * Posts to /api/v1/fleet/force-release-lock with the issue's owner/repo/number
 * and an optional reason. The backend enforces owner/admin RBAC and returns 403
 * for everyone else — we surface that (and any other) error inline rather than
 * trying to gate the button client-side, where role data isn't available.
 */
export function ForceReleaseDialog({
  run,
  open,
  onOpenChange,
  onReleased,
}: ForceReleaseDialogProps) {
  const [reason, setReason] = useState('');

  const parts = splitRepoSlug(run?.repo);
  const canSubmit = !!run && run.issue_number != null && !!parts;

  const mutation = useMutation<ForceReleaseLockResponse, Error>({
    mutationFn: async () => {
      if (!run || run.issue_number == null || !parts) {
        throw new Error('Missing repository or issue for this run.');
      }
      return apiFetch<ForceReleaseLockResponse>('/fleet/force-release-lock', {
        method: 'POST',
        body: JSON.stringify({
          issue_number: run.issue_number,
          owner: parts.owner,
          repo: parts.repo,
          reason: reason.trim() || undefined,
        }),
      });
    },
    onSuccess: () => {
      onReleased();
      handleOpenChange(false);
    },
  });

  const handleOpenChange = (next: boolean) => {
    if (!next) {
      setReason('');
      mutation.reset();
    }
    onOpenChange(next);
  };

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Unlock className="h-5 w-5 text-red-600" />
            Force release lock
          </DialogTitle>
          <DialogDescription>
            This clears the claim-lock on{' '}
            {run?.issue_number != null ? (
              <span className="font-medium text-foreground">
                #{run.issue_number}
                {run.issue_title ? ` ${run.issue_title}` : ''}
              </span>
            ) : (
              'this issue'
            )}
            {parts ? (
              <>
                {' '}
                in{' '}
                <span className="font-mono text-foreground">
                  {parts.owner}/{parts.repo}
                </span>
              </>
            ) : null}
            . Use this only when an agent has died or abandoned the work — the
            lock is blocking the task without active progress behind it.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-1.5">
          <label htmlFor="release-reason" className="text-xs font-medium">
            Reason (optional)
          </label>
          <Textarea
            id="release-reason"
            placeholder="e.g. agent process exited without releasing the lock"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={3}
          />
        </div>

        {mutation.isError && (
          <div className="flex items-start gap-2 rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{mutation.error?.message || 'Failed to release the lock.'}</span>
          </div>
        )}

        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => handleOpenChange(false)}
            disabled={mutation.isPending}
          >
            Cancel
          </Button>
          <Button
            variant="destructive"
            onClick={() => mutation.mutate()}
            disabled={!canSubmit || mutation.isPending}
            className="gap-1.5"
          >
            {mutation.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Unlock className="h-4 w-4" />
            )}
            Release lock
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
