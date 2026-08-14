'use client';

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Hand, Loader2, Lock, Unlock } from 'lucide-react';
import { relativeTime as when } from '@/lib/relative-time';
import { toast } from 'sonner';

// Lock hand-off UX (atlas #601). Polls GET /lock so the current holder sees "request to edit" signals
// live; a non-holder can ask for the lock, and the holder can hand it to a waiter or release it.
// Sits on the existing is_locked/locked_by model — the request queue is ephemeral (Redis), fail-safe.

type LockStatus = {
  is_locked: boolean;
  locked_by_id: string | null;
  locked_by_username: string | null;
  locked_at: string | null;
  lock_reason: string | null;
  is_holder: boolean;
  requests: { user_id: string; name: string | null; at: number | null }[];
};

export function LockBanner({
  owner,
  repo,
  docId,
  onChange,
}: {
  owner: string;
  repo: string;
  docId: string;
  // Bubble the authoritative lock identity up so the editor can enable/disable editing accordingly.
  onChange?: (s: { isLocked: boolean; lockedByUsername: string | null; isHolder: boolean }) => void;
}) {
  const qc = useQueryClient();
  const { data: lock } = useApiQuery<LockStatus>(
    queryKeys.docs.lock(owner, repo, docId),
    `/repos/${owner}/${repo}/documents/${docId}/lock`,
    { refetchInterval: 15000 }, // poll so the holder sees new edit requests without reloading
  );
  const [busy, setBusy] = useState(false);
  const [requested, setRequested] = useState(false);

  useEffect(() => {
    if (lock) onChange?.({ isLocked: lock.is_locked, lockedByUsername: lock.locked_by_username, isHolder: lock.is_holder });
  }, [lock?.is_locked, lock?.locked_by_username, lock?.is_holder]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!lock || !lock.is_locked) return null;
  const refresh = () => qc.invalidateQueries({ queryKey: queryKeys.docs.lock(owner, repo, docId) });

  const requestEdit = async () => {
    setBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/lock/request`, { method: 'POST' });
      setRequested(true);
      refresh();
      toast.success(`Asked ${lock.locked_by_username ?? 'the holder'} to hand over the lock`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to request edit');
    } finally {
      setBusy(false);
    }
  };

  const handoff = async (username: string) => {
    setBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/lock/handoff`, {
        method: 'POST', body: JSON.stringify({ username }),
      });
      refresh();
      qc.invalidateQueries({ queryKey: queryKeys.docs.detail(owner, repo, docId) });
      toast.success(`Lock handed to ${username}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to hand off');
    } finally {
      setBusy(false);
    }
  };

  const release = async () => {
    setBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/unlock`, {
        method: 'POST', body: JSON.stringify({ reason: null }),
      });
      refresh();
      qc.invalidateQueries({ queryKey: queryKeys.docs.detail(owner, repo, docId) });
      toast.success('Lock released');
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to release');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-200">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Lock className="h-4 w-4 shrink-0" />
          <span>
            {lock.is_holder ? (
              <>You hold the edit lock</>
            ) : (
              <>Locked for editing by <strong>{lock.locked_by_username}</strong></>
            )}
            {lock.locked_at && <span className="text-amber-700/80 dark:text-amber-300/70"> · since {when(lock.locked_at).rel}</span>}
            {lock.lock_reason && <> — {lock.lock_reason}</>}
          </span>
        </div>
        <div className="ml-4 flex shrink-0 gap-2">
          {lock.is_holder ? (
            <Button
              variant="outline" size="sm"
              className="border-amber-400 text-amber-800 hover:bg-amber-100 dark:border-amber-600 dark:text-amber-200 dark:hover:bg-amber-900"
              onClick={release} disabled={busy}
            >
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <><Unlock className="h-3.5 w-3.5 mr-1.5" /> Release lock</>}
            </Button>
          ) : (
            <Button
              variant="outline" size="sm"
              className="border-amber-400 text-amber-800 hover:bg-amber-100 dark:border-amber-600 dark:text-amber-200 dark:hover:bg-amber-900"
              onClick={requestEdit} disabled={busy || requested}
            >
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <><Hand className="h-3.5 w-3.5 mr-1.5" /> {requested ? 'Requested' : 'Request to edit'}</>}
            </Button>
          )}
        </div>
      </div>

      {/* Holder-only: who's waiting for the lock, each handed off with one click. */}
      {lock.is_holder && lock.requests.length > 0 && (
        <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-amber-300/60 pt-2 dark:border-amber-700/60">
          <span className="text-[12px] text-amber-700 dark:text-amber-300">Waiting to edit:</span>
          {lock.requests.map((r) => (
            <button
              key={r.user_id}
              type="button"
              onClick={() => handoff(r.name || '')}
              disabled={busy || !r.name}
              className="flex items-center gap-1 rounded-full border border-amber-400 bg-amber-100 px-2 py-0.5 text-[12px] hover:bg-amber-200 disabled:opacity-50 dark:border-amber-600 dark:bg-amber-900 dark:hover:bg-amber-800"
              title={`Hand the lock to ${r.name}`}
            >
              <Hand className="h-3 w-3" /> {r.name || 'someone'}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
