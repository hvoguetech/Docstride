'use client';

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger,
} from '@/components/ui/dialog';
import { ShieldCheck, Loader2, X, Users2 } from 'lucide-react';

// Workspace doc-space grants (atlas #421/#437): grant a PERSON or TEAM viewer/editor access
// across EVERY document & folder in the workspace (Confluence-style space permission). FGA-only,
// owner/admin-managed. Backend: GET/POST/DELETE /workspaces/{slug}/doc-grants (see #423).

type Grant = { kind: 'user' | 'team'; id: string; username?: string; name: string; role: 'viewer' | 'editor' };
type Team = { id: string; name: string };

export function ManageAccessDialog({ slug, children }: { slug: string; children?: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const [grants, setGrants] = useState<Grant[]>([]);
  const [teams, setTeams] = useState<Team[]>([]);
  const [username, setUsername] = useState('');
  const [role, setRole] = useState('viewer');
  const [teamId, setTeamId] = useState('');
  const [teamRole, setTeamRole] = useState('viewer');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const base = `/workspaces/${slug}/doc-grants`;
  const refresh = useCallback(async () => {
    try { setGrants(await apiFetch<Grant[]>(base)); } catch { /* 403 if not a manager */ }
  }, [base]);
  const loadTeams = useCallback(async () => {
    try { setTeams(await apiFetch<Team[]>(`/workspaces/${slug}/teams`)); } catch { setTeams([]); }
  }, [slug]);
  useEffect(() => { if (open) { refresh(); loadTeams(); } }, [open, refresh, loadTeams]);

  const post = async (body: unknown, onOk?: () => void) => {
    if (busy) return;
    setBusy(true); setError(null);
    try {
      await apiFetch(base, { method: 'POST', body: JSON.stringify(body) });
      onOk?.();
      await refresh();
    } catch (e: any) {
      setError(e?.message || 'Failed to grant access');
    } finally {
      setBusy(false);
    }
  };
  const addUser = () => { const u = username.trim(); if (u) post({ username: u, role }, () => setUsername('')); };
  const addTeam = () => { if (teamId) post({ team_id: teamId, role: teamRole }, () => setTeamId('')); };

  const revoke = async (granteeId: string) => {
    setBusy(true); setError(null);
    try {
      await apiFetch(`${base}/${encodeURIComponent(granteeId)}`, { method: 'DELETE' });
      await refresh();
    } catch (e: any) {
      setError(e?.message || 'Failed to revoke');
    } finally {
      setBusy(false);
    }
  };
  // A role change re-POSTs the grant (server swaps viewer↔editor). team id token strips the prefix.
  const changeRole = (g: Grant, newRole: string) =>
    post(g.kind === 'team' ? { team_id: g.id.replace(/^team:/, ''), role: newRole } : { username: g.id, role: newRole });

  return (
    <Dialog open={open} onOpenChange={(o) => { setOpen(o); if (!o) { setError(null); setUsername(''); setTeamId(''); } }}>
      <DialogTrigger asChild>
        {children ?? (
          <Button variant="outline" size="sm"><ShieldCheck className="mr-1.5 h-4 w-4" /> Manage access</Button>
        )}
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Manage workspace document access</DialogTitle>
          <DialogDescription>
            Grant a person or team access to <b>every document</b> in this workspace. <b>Viewer</b> =
            read-only; <b>editor</b> = edit + submit-for-review. Owners &amp; admins always see everything.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-3 py-1">
          {/* Add a person */}
          <div className="flex items-end gap-2">
            <div className="flex-1 space-y-1">
              <Label htmlFor="grant-username">Person</Label>
              <Input
                id="grant-username"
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

          {/* Add a team — or a hint to create one when the workspace has none yet (atlas #437). */}
          {teams.length > 0 ? (
            <div className="flex items-end gap-2">
              <div className="flex-1 space-y-1">
                <Label htmlFor="grant-team">Team</Label>
                <select
                  id="grant-team"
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
              <Button onClick={addTeam} disabled={busy || !teamId} title="Grant to team">
                <Users2 className="h-4 w-4" />
              </Button>
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">
              <Users2 className="mr-1 inline h-3.5 w-3.5" />
              Want to grant a whole group?{' '}
              <a href={`/workspaces/${slug}/team`} className="underline hover:text-foreground">Create a team</a>
              {' '}in this workspace, then it’ll appear here.
            </p>
          )}

          {error && <p className="text-sm text-destructive">{error}</p>}

          {/* Current grants */}
          <div className="space-y-1">
            <Label className="text-xs text-muted-foreground">People &amp; teams with workspace-wide access</Label>
            {grants.length === 0 ? (
              <p className="text-sm text-muted-foreground">No workspace-wide grants yet.</p>
            ) : (
              grants.map((g) => (
                <div key={g.id} className="flex items-center gap-2 rounded border px-2 py-1.5 text-sm">
                  {g.kind === 'team' ? <Users2 className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /> : null}
                  <span className="min-w-0 flex-1 truncate">{g.name}</span>
                  <select
                    value={g.role}
                    onChange={(e) => changeRole(g, e.target.value)}
                    disabled={busy}
                    className="h-7 rounded-md border bg-background px-1.5 text-xs disabled:opacity-50"
                    aria-label={`Access role for ${g.name}`}
                  >
                    <option value="viewer">Viewer</option>
                    <option value="editor">Editor</option>
                  </select>
                  <button
                    type="button"
                    onClick={() => revoke(g.id)}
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
