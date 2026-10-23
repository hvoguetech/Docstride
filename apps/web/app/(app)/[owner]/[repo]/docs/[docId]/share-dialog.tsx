'use client';

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger,
} from '@/components/ui/dialog';
import { Share2, Loader2, X, Globe, Users2 } from 'lucide-react';
import { IconTooltip } from '@/components/ui/icon-tooltip';

// Per-document sharing (atlas #259, #402). Grant a PERSON, a TEAM, or EVERYONE (public)
// viewer/editor access, independent of repo membership. Team/public grants live in the FGA
// authorization service (not the DB share table), so they only appear when FGA is enabled.
// Server gates management to the repo owner / workspace owner-admin / doc author.

type Share = {
  id: string; user_id: string; username: string | null; role: string;
  created_at?: string | null; kind?: 'user' | 'public' | 'team';
};
type Team = { id: string; name: string };

export function ShareDialog({
  owner,
  repo,
  docId,
  iconOnly = false,
}: {
  owner: string;
  repo: string;
  docId: string;
  iconOnly?: boolean; // compact trigger (icon + tooltip) for tight headers
}) {
  const [open, setOpen] = useState(false);
  const [shares, setShares] = useState<Share[]>([]);
  const [teams, setTeams] = useState<Team[]>([]);
  const [username, setUsername] = useState('');
  const [role, setRole] = useState('viewer');
  const [teamId, setTeamId] = useState('');
  const [teamRole, setTeamRole] = useState('viewer');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const base = `/repos/${owner}/${repo}/documents/${docId}/shares`;
  const refresh = useCallback(async () => {
    try { setShares(await apiFetch<Share[]>(base)); } catch { /* 403 if not a manager */ }
  }, [base]);
  const loadTeams = useCallback(async () => {
    try { setTeams(await apiFetch<Team[]>(`/repos/${owner}/${repo}/teams`)); } catch { setTeams([]); }
  }, [owner, repo]);
  useEffect(() => { if (open) { refresh(); loadTeams(); } }, [open, refresh, loadTeams]);

  const post = async (body: unknown, onOk?: () => void) => {
    if (busy) return;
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
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`${base}/${encodeURIComponent(granteeId)}`, { method: 'DELETE' });
      await refresh();
    } catch (e: any) {
      setError(e?.message || 'Failed to revoke');
    } finally {
      setBusy(false);
    }
  };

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
    <Dialog open={open} onOpenChange={(o) => { setOpen(o); if (!o) { setError(null); setUsername(''); setTeamId(''); } }}>
      {iconOnly ? (
        <IconTooltip label="Share">
          <DialogTrigger asChild>
            <Button variant="ghost" size="sm" className="h-8 w-8 shrink-0 p-0" aria-label="Share">
              <Share2 className="h-4 w-4" />
            </Button>
          </DialogTrigger>
        </IconTooltip>
      ) : (
        <DialogTrigger asChild>
          <Button variant="ghost" size="sm" className="h-8 shrink-0" title="Share this document">
            <Share2 className="h-4 w-4 mr-1.5" /> Share
          </Button>
        </DialogTrigger>
      )}
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Share document</DialogTitle>
          <DialogDescription>
            Give access independent of repo membership. <b>Viewer</b> = read-only; <b>editor</b> =
            edit + submit-for-review (never approve / lock / waive).
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-3 py-1">
          {/* Add a person */}
          <div className="flex items-end gap-2">
            <div className="flex-1 space-y-1">
              <Label htmlFor="share-username">Person</Label>
              <Input
                id="share-username"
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

          {/* Add a team (only when the workspace has teams) */}
          {teams.length > 0 && (
            <div className="flex items-end gap-2">
              <div className="flex-1 space-y-1">
                <Label htmlFor="share-team">Team</Label>
                <select
                  id="share-team"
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

          {/* Public */}
          {!sharedPublic && (
            <Button variant="outline" size="sm" className="w-full" onClick={makePublic} disabled={busy}>
              <Globe className="h-4 w-4 mr-1.5" /> Share with anyone in the workspace (viewer)
            </Button>
          )}

          {error && <p className="text-sm text-destructive">{error}</p>}

          {/* Grants */}
          <div className="space-y-1">
            <Label className="text-xs text-muted-foreground">People &amp; teams with access</Label>
            {shares.length === 0 ? (
              <p className="text-sm text-muted-foreground">Not shared with anyone yet.</p>
            ) : (
              shares.map((s) => {
                const isUser = s.kind === 'user' || s.kind === undefined;
                return (
                  <div key={s.id} className="flex items-center gap-2 rounded border px-2 py-1.5 text-sm">
                    {s.kind === 'public' ? <Globe className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                      : s.kind === 'team' ? <Users2 className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /> : null}
                    <span className="min-w-0 flex-1 truncate">{s.username}</span>
                    {isUser ? (
                      <select
                        value={s.role}
                        onChange={(e) => changeRole(s.username!, e.target.value)}
                        disabled={busy}
                        className="h-7 rounded-md border bg-background px-1.5 text-xs disabled:opacity-50"
                        aria-label={`Access role for ${s.username}`}
                      >
                        <option value="viewer">Viewer</option>
                        <option value="editor">Editor</option>
                      </select>
                    ) : (
                      <span className="rounded bg-muted px-1.5 py-0.5 text-xs capitalize">{s.role}</span>
                    )}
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
                );
              })
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
