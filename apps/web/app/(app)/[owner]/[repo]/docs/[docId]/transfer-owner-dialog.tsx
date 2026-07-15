'use client';

import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { queryKeys } from '@/lib/query-keys';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import { UserCog, Loader2 } from 'lucide-react';

/**
 * Reassign a document's author (ownership) to another workspace member.
 * Human, owner/admin-gated on the server; attribution only — access stays role-based.
 */
export function TransferOwnerDialog({
  owner, repo, docId, open: openProp, onOpenChange, showTrigger = true,
}: {
  owner: string; repo: string; docId: string;
  // Optional controlled mode — lets a parent (e.g. a "More" menu item) open it without the
  // built-in trigger button.
  open?: boolean; onOpenChange?: (o: boolean) => void; showTrigger?: boolean;
}) {
  const queryClient = useQueryClient();
  const [openState, setOpenState] = useState(false);
  const open = openProp ?? openState;
  const setOpen = onOpenChange ?? setOpenState;
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    const newAuthor = value.trim();
    if (!newAuthor) {
      setError('Enter a username or user id.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/transfer`, {
        method: 'POST',
        body: JSON.stringify({ new_author: newAuthor }),
      });
      await queryClient.invalidateQueries({ queryKey: queryKeys.docs.detail(owner, repo, docId) });
      setOpen(false);
      setValue('');
    } catch (e: any) {
      // apiFetch surfaces the API's detail message (403 / 404 / 422) — show it verbatim.
      setError(e?.message || 'Transfer failed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => { setOpen(o); if (!o) { setError(null); setValue(''); } }}>
      {showTrigger && (
        <DialogTrigger asChild>
          <Button variant="ghost" size="sm" className="h-8 shrink-0" title="Transfer this spec's owner to another user">
            <UserCog className="h-4 w-4 mr-1.5" /> Transfer owner
          </Button>
        </DialogTrigger>
      )}
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Transfer owner</DialogTitle>
          <DialogDescription>
            Reassign this spec&apos;s author to another workspace member. Ownership is attribution —
            access to the spec stays governed by workspace roles. Requires repo owner / workspace admin.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2 py-1">
          <Label htmlFor="transfer-new-author">New owner (username or user id)</Label>
          <Input
            id="transfer-new-author"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !busy) submit(); }}
            placeholder="e.g. alice"
            autoFocus
          />
          {error && <p className="text-sm text-destructive">{error}</p>}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => setOpen(false)} disabled={busy}>Cancel</Button>
          <Button onClick={submit} disabled={busy || !value.trim()}>
            {busy && <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />} Transfer
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
