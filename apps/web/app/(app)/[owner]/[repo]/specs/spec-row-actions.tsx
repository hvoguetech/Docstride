'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '@/components/ui/dialog';
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import { MoreHorizontal, History, Lock, Unlock } from 'lucide-react';

interface SpecRowActionsProps {
  owner: string;
  repo: string;
  spec: { id: string; title: string; is_locked: boolean };
}

/**
 * Per-spec actions on the Spec Board — surfaces two Document Editor capabilities on the
 * board without opening the full editor:
 *   • Version history → deep-links into the editor with its revisions panel open (?history=1).
 *   • Lock / Unlock   → posts to the existing /documents/{id}/lock|unlock endpoints (reason
 *     optional), then invalidates the board query so the lock badge updates in place.
 */
export function SpecRowActions({ owner, repo, spec }: SpecRowActionsProps) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [lockOpen, setLockOpen] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);

  const locked = spec.is_locked;

  const submitLock = async () => {
    setBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${spec.id}/${locked ? 'unlock' : 'lock'}`, {
        method: 'POST',
        body: JSON.stringify({ reason: reason.trim() || null }),
      });
      await queryClient.invalidateQueries({ queryKey: ['specs-overview', owner, repo] });
      toast.success(locked ? 'Spec unlocked' : 'Spec locked');
      setLockOpen(false);
      setReason('');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : locked ? 'Unlock failed' : 'Lock failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" className="h-7 w-7 p-0" aria-label="Spec actions">
            <MoreHorizontal className="h-4 w-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-44">
          <DropdownMenuItem onSelect={() => router.push(`/${owner}/${repo}/docs/${spec.id}?history=1`)}>
            <History className="h-4 w-4 mr-2" /> Version history
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={(e) => { e.preventDefault(); setLockOpen(true); }}>
            {locked ? <Unlock className="h-4 w-4 mr-2" /> : <Lock className="h-4 w-4 mr-2" />}
            {locked ? 'Unlock…' : 'Lock…'}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <Dialog open={lockOpen} onOpenChange={setLockOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{locked ? 'Unlock spec' : 'Lock spec'}</DialogTitle>
            <DialogDescription>
              {locked
                ? 'Unlocking lets this spec be edited again.'
                : 'Locking prevents edits until it is unlocked. Optionally note why.'}
            </DialogDescription>
          </DialogHeader>
          <Textarea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={locked ? 'Reason for unlocking (optional)' : 'Reason for locking (optional)'}
            rows={3}
          />
          <DialogFooter>
            <Button variant="ghost" onClick={() => setLockOpen(false)} disabled={busy}>
              Cancel
            </Button>
            <Button onClick={submitLock} disabled={busy}>
              {busy ? (locked ? 'Unlocking…' : 'Locking…') : locked ? 'Unlock' : 'Lock'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
