'use client';

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger,
} from '@/components/ui/dialog';
import { Share2, Loader2, X } from 'lucide-react';

// Per-document sharing (atlas #259). Grant a teammate viewer (read) or editor (edit +
// submit-for-review, never approve/lock) access, independent of repo membership. Server gates
// management to the repo owner / workspace owner-admin / doc author.

type Share = { id: string; user_id: string; username: string; role: string; created_at: string };

export function ShareDialog({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const [open, setOpen] = useState(false);
  const [shares, setShares] = useState<Share[]>([]);
  const [username, setUsername] = useState('');
  const [role, setRole] = useState('viewer');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const base = `/repos/${owner}/${repo}/documents/${docId}/shares`;
  const refresh = useCallback(async () => {
    try { setShares(await apiFetch<Share[]>(base)); } catch { /* 403 if not a manager */ }
  }, [base]);
  useEffect(() => { if (open) refresh(); }, [open, refresh]);

  const add = async () => {
    const u = username.trim();
    if (!u || busy) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(base, { method: 'POST', body: JSON.stringify({ username: u, role }) });
      setUsername('');
      await refresh();
    } catch (e: any) {
      setError(e?.message || 'Failed to share');
    } finally {
      setBusy(false);
    }
  };

  const revoke = async (userId: string) => {
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`${base}/${userId}`, { method: 'DELETE' });
      await refresh();
    } catch (e: any) {
      setError(e?.message || 'Failed to revoke');
    } finally {
      setBusy(false);
    }
  };

  // Change an existing grant's role in place. The share POST is idempotent per
  // (doc, user) — re-granting the same user updates their role.
  const changeRole = async (uname: string, newRole: string) => {
    setBusy(true);
    setError(null);
    try {
      await apiFetch(base, { method: 'POST', body: JSON.stringify({ username: uname, role: newRole }) });
      await refresh();
    } catch (e: any) {
      setError(e?.message || 'Failed to update role');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => { setOpen(o); if (!o) { setError(null); setUsername(''); } }}>
      <DialogTrigger asChild>
        <Button variant="ghost" size="sm" className="h-8 shrink-0" title="Share this document with specific people">
          <Share2 className="h-4 w-4 mr-1.5" /> Share
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Share document</DialogTitle>
          <DialogDescription>
            Give a teammate access to this document, independent of repo membership. <b>Viewer</b> =
            read-only; <b>editor</b> = edit + submit-for-review (never approve / lock / waive).
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-3 py-1">
          <div className="flex items-end gap-2">
            <div className="flex-1 space-y-1">
              <Label htmlFor="share-username">Username</Label>
              <Input
                id="share-username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !busy) add(); }}
                placeholder="e.g. bob"
                autoFocus
              />
            </div>
            <select
              value={role}
              onChange={(e) => setRole(e.target.value)}
              className="h-9 rounded-md border bg-background px-2 text-sm"
              aria-label="Access role"
            >
              <option value="viewer">Viewer</option>
              <option value="editor">Editor</option>
            </select>
            <Button onClick={add} disabled={busy || !username.trim()}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Add'}
            </Button>
          </div>
          {error && <p className="text-sm text-destructive">{error}</p>}

          <div className="space-y-1">
            <Label className="text-xs text-muted-foreground">People with access</Label>
            {shares.length === 0 ? (
              <p className="text-sm text-muted-foreground">Not shared with anyone yet.</p>
            ) : (
              shares.map((s) => (
                <div key={s.id} className="flex items-center gap-2 rounded border px-2 py-1.5 text-sm">
                  <span className="min-w-0 flex-1 truncate">{s.username}</span>
                  <select
                    value={s.role}
                    onChange={(e) => changeRole(s.username, e.target.value)}
                    disabled={busy}
                    className="h-7 rounded-md border bg-background px-1.5 text-xs disabled:opacity-50"
                    aria-label={`Access role for ${s.username}`}
                    title="Change access role"
                  >
                    <option value="viewer">Viewer</option>
                    <option value="editor">Editor</option>
                  </select>
                  <button
                    type="button"
                    onClick={() => revoke(s.user_id)}
                    disabled={busy}
                    className="text-muted-foreground hover:text-red-600 disabled:opacity-50"
                    title="Revoke access"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
