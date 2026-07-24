'use client';

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Loader2, X, Globe, Users2 } from 'lucide-react';

// Per-folder sharing (atlas #259, #402). Sharing a folder cascades (recursively) to every doc
// under it. Grant a person, a TEAM, or everyone in the workspace (public). Team/public grants
// are FGA-only. Server gates management to the repo owner / workspace owner-admin.

type Share = {
  id: string; user_id: string; username: string | null; role: string;
  created_at?: string | null; kind?: 'user' | 'public' | 'team';
};
type Team = { id: string; name: string };

export function FolderShareDialog({
  owner, repo, folderId, folderName, open, onOpenChange,
}: {
  owner: string;
  repo: string;
  folderId: string | null;
  folderName?: string;
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const [shares, setShares] = useState<Share[]>([]);
  const [teams, setTeams] = useState<Team[]>([]);
  const [username, setUsername] = useState('');
  const [role, setRole] = useState('viewer');
  const [teamId, setTeamId] = useState('');
  const [teamRole, setTeamRole] = useState('viewer');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const base = folderId ? `/repos/${owner}/${repo}/folders/${folderId}/shares` : null;
  const refresh = useCallback(async () => {
    if (!base) return;
    try { setShares(await apiFetch<Share[]>(base)); } catch { /* 403 if not a manager */ }
  }, [base]);
  const loadTeams = useCallback(async () => {
    try { setTeams(await apiFetch<Team[]>(`/repos/${owner}/${repo}/teams`)); } catch { setTeams([]); }
  }, [owner, repo]);
  useEffect(() => { if (open) { refresh(); loadTeams(); } }, [open, refresh, loadTeams]);

  const post = async (body: unknown, onOk?: () => void) => {
    if (!base || busy) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch(base, { method: 'POST', body: JSON.stringify(body) });
      onOk?.();
      await refresh();
    } catch (e: any) {
      setError(e?.message || 'Failed to share');
    } finally {
      setBusy(false);
    }
  };

  const addUser = () => { const u = username.trim(); if (u) post({ username: u, role }, () => setUsername('')); };
  const addTeam = () => { if (teamId) post({ team_id: teamId, role: teamRole }, () => setTeamId('')); };
  const makePublic = () => post({ public: true, role: 'viewer' });
  const sharedPublic = shares.some((s) => s.kind === 'public');

  const revoke = async (granteeId: string) => {
    if (!base) return;
    setBusy(true);
    setError(null);
    try { await apiFetch(`${base}/${encodeURIComponent(granteeId)}`, { method: 'DELETE' }); await refresh(); }
    catch (e: any) { setError(e?.message || 'Failed to revoke'); } finally { setBusy(false); }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => { onOpenChange(o); if (!o) { setError(null); setUsername(''); setTeamId(''); } }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Share folder{folderName ? ` — ${folderName}` : ''}</DialogTitle>
          <DialogDescription>
            Share this folder; its documents — including sub-folders — inherit the grant.
            <b> Viewer</b> = read-only; <b>editor</b> = edit + submit-for-review (never approve / lock).
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-3 py-1">
          <div className="flex items-end gap-2">
            <div className="flex-1 space-y-1">
              <Label htmlFor="folder-share-username">Person</Label>
              <Input
                id="folder-share-username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !busy) addUser(); }}
                placeholder="username or email"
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
            <Button onClick={addUser} disabled={busy || !username.trim()}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Add'}
            </Button>
          </div>

          {teams.length > 0 && (
            <div className="flex items-end gap-2">
              <div className="flex-1 space-y-1">
                <Label htmlFor="folder-share-team">Team</Label>
                <select
                  id="folder-share-team"
                  value={teamId}
                  onChange={(e) => setTeamId(e.target.value)}
                  className="h-9 w-full rounded-md border bg-background px-2 text-sm"
                >
                  <option value="">Select a team…</option>
                  {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select>
              </div>
              <select
                value={teamRole}
                onChange={(e) => setTeamRole(e.target.value)}
                className="h-9 rounded-md border bg-background px-2 text-sm"
                aria-label="Team access role"
              >
                <option value="viewer">Viewer</option>
                <option value="editor">Editor</option>
              </select>
              <Button onClick={addTeam} disabled={busy || !teamId} title="Share with team">
                <Users2 className="h-4 w-4" />
              </Button>
            </div>
          )}

          {!sharedPublic && (
            <Button variant="outline" size="sm" className="w-full" onClick={makePublic} disabled={busy}>
              <Globe className="h-4 w-4 mr-1.5" /> Share with anyone in the workspace (viewer)
            </Button>
          )}

          {error && <p className="text-sm text-destructive">{error}</p>}

          <div className="space-y-1">
            <Label className="text-xs text-muted-foreground">People &amp; teams with access</Label>
            {shares.length === 0 ? (
              <p className="text-sm text-muted-foreground">Not shared with anyone yet.</p>
            ) : (
              shares.map((s) => (
                <div key={s.id} className="flex items-center gap-2 rounded border px-2 py-1.5 text-sm">
                  {s.kind === 'public' ? <Globe className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    : s.kind === 'team' ? <Users2 className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /> : null}
                  <span className="min-w-0 flex-1 truncate">{s.username}</span>
                  <span className="rounded bg-muted px-1.5 py-0.5 text-xs capitalize">{s.role}</span>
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
