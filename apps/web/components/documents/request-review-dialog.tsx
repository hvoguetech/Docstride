'use client';

/**
 * RequestReviewDialog — pick who should review a document and open a pending review for each (POST
 * …/documents/{docId}/request-review). Leave everyone unchecked and the author becomes the sole
 * approver (the backend opens a pending review for the requester). Used from the document's people
 * popover and from the Share dialog.
 */

import { useEffect, useMemo, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Input } from '@/components/ui/input';
import { Checkbox } from '@/components/ui/checkbox';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Loader2, UserCheck } from 'lucide-react';

type Member = { username: string; email?: string | null; user_type?: string | null };

export function RequestReviewDialog({
  slug, docId, open, onClose, onRequested, preselect,
}: {
  slug: string; docId: string; open: boolean; onClose: () => void;
  onRequested?: () => void;
  // Optionally pre-check some usernames (e.g. the people just granted access in the Share dialog).
  preselect?: string[];
}) {
  const [members, setMembers] = useState<Member[]>([]);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState('');
  const [message, setMessage] = useState('');
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [sending, setSending] = useState(false);

  useEffect(() => {
    if (!open) return;
    setPicked(new Set(preselect ?? []));
    setMessage('');
    setQuery('');
  }, [open, preselect]);

  useEffect(() => {
    if (!open || !slug) return;
    let cancelled = false;
    setLoading(true);
    apiFetch<Member[]>(`/workspaces/${slug}/members`)
      .catch(() => [] as Member[])
      .then((m) => {
        if (cancelled) return;
        setMembers((Array.isArray(m) ? m : []).filter((x) => x.user_type !== 'agent'));
        setLoading(false);
      });
    return () => { cancelled = true; };
  }, [open, slug]);

  const q = query.trim().toLowerCase();
  const shown = useMemo(
    () => (!q ? members : members.filter((m) => m.username.toLowerCase().includes(q) || (m.email || '').toLowerCase().includes(q))),
    [members, q],
  );
  const toggle = (u: string) => setPicked((p) => { const n = new Set(p); n.has(u) ? n.delete(u) : n.add(u); return n; });

  const submit = async () => {
    setSending(true);
    try {
      const res = await apiFetch<{ reviewers: number }>(`/workspaces/${slug}/documents/${docId}/request-review`, {
        method: 'POST',
        body: JSON.stringify({ reviewer_usernames: [...picked], message: message.trim() || null }),
      });
      const n = res?.reviewers ?? 0;
      toast.success(picked.size === 0
        ? 'You are the only approver — approve it when you’re ready.'
        : `Review requested from ${n} ${n === 1 ? 'person' : 'people'}`);
      onRequested?.();
      onClose();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not request review');
    } finally { setSending(false); }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o && !sending) onClose(); }}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><UserCheck className="h-4 w-4" /> Request review</DialogTitle>
          <DialogDescription>
            Pick who should review this document. Leave everyone unchecked to approve it yourself —
            you&apos;ll be the only approver.
          </DialogDescription>
        </DialogHeader>

        <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search people…" className="h-8" />

        <ScrollArea className="h-52 rounded-md border">
          <div className="p-1">
            {loading ? (
              <div className="flex justify-center py-8"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
            ) : shown.length === 0 ? (
              <p className="px-2 py-6 text-center text-xs text-muted-foreground">No people match.</p>
            ) : (
              shown.map((m) => (
                <label key={m.username} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm hover:bg-accent">
                  <Checkbox checked={picked.has(m.username)} onCheckedChange={() => toggle(m.username)} />
                  <span className="truncate">@{m.username}</span>
                  {m.email && <span className="ml-auto shrink-0 truncate text-[10px] text-muted-foreground">{m.email}</span>}
                </label>
              ))
            )}
          </div>
        </ScrollArea>

        <Textarea
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder="Add a note for the reviewers (optional)…"
          className="min-h-[60px]"
        />

        <DialogFooter className="items-center gap-2 sm:justify-between">
          <span className="text-xs text-muted-foreground">
            {picked.size > 0 ? `${picked.size} selected` : 'No one selected — you’ll be the approver'}
          </span>
          <div className="flex gap-2">
            <Button variant="ghost" onClick={onClose} disabled={sending}>Cancel</Button>
            <Button onClick={submit} disabled={sending} className="gap-1.5">
              {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <UserCheck className="h-4 w-4" />} Request review
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
